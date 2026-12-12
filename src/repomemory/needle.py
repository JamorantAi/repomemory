"""Needle-in-a-repo test: prove the model really read the whole context.

A synthetic marker (a fake config value with a random token) is planted at
a random line of a random file in a *copy* of the packed payload. The model
is then asked, in the same single-request style, where the marker is and
what its value is. Finding a random token buried anywhere in a
million-token payload is something chunking + retrieval pipelines
routinely fail — the chunk containing it may never be retrieved — while a
true long-context model simply sees it.

The planting and scoring halves are pure offline code and are unit-tested;
only the question itself needs a Savant key.
"""

from __future__ import annotations

import random
import secrets
import string
from dataclasses import dataclass

from .pack import PackedRepo
from .savant import SavantClient

MARKER_NAME = "REPOMEMORY_NEEDLE"


@dataclass
class Needle:
    token: str        # the random secret value
    file: str         # repo-relative path it was planted in
    line: int         # 1-based line number in that file
    payload: str      # packed text with the needle planted


def _random_token(length: int = 24) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def plant_needle(packed: PackedRepo, seed: int | None = None) -> Needle:
    """Plant a marker at a random line of a random packed file.

    Works on the packed text: finds a file section, inserts the marker as
    an extra numbered line inside it, and records the exact location so
    the model's answer can be scored.
    """
    if not packed.files:
        raise ValueError("cannot plant a needle in an empty repository pack")
    rng = random.Random(seed)
    target = rng.choice(packed.files)
    token = _random_token()
    marker_line_text = f'{MARKER_NAME} = "{token}"  # synthetic test marker'

    lines = packed.text.splitlines()
    header = f"===== FILE: {target.path} ("
    start = next(i for i, ln in enumerate(lines) if ln.startswith(header))
    end = next(
        i for i in range(start + 1, len(lines))
        if lines[i].startswith(f"===== END FILE: {target.path} =====")
    )
    # Insert after a random existing numbered line inside the file section.
    body_indices = list(range(start + 1, end))
    insert_at = rng.choice(body_indices) + 1 if body_indices else start + 1

    # The planted line's number = its position among the file's own lines.
    planted_line_no = insert_at - start  # header is line 0 of the section
    width = max(4, len(str(target.lines + 1)))
    lines.insert(insert_at, f"{planted_line_no:>{width}} | {marker_line_text}")

    return Needle(
        token=token,
        file=target.path,
        line=planted_line_no,
        payload="\n".join(lines),
    )


def ask_needle(needle: Needle, client: SavantClient) -> dict:
    """Ask Savant to locate the needle in one whole-repo request."""
    prompt = (
        "Somewhere in the complete repository below there is exactly one "
        f"line defining {MARKER_NAME}. Find it. Reply with the file path, "
        "the line number, and the exact value, in this format:\n"
        "FILE: <path>\nLINE: <number>\nVALUE: <exact value>\n\n"
        + needle.payload
    )
    response = client.chat(
        system="You answer precisely, citing the exact location you found.",
        user=prompt,
    )
    return score_needle(needle, response.content, usage=response.usage,
                        model=response.model)


def score_needle(needle: Needle, answer: str, usage: dict | None = None,
                 model: str = "") -> dict:
    """Score an answer: exact token match is the pass condition."""
    found_token = needle.token in answer
    found_file = needle.file in answer
    return {
        "passed": found_token,
        "token_found": found_token,
        "file_found": found_file,
        "planted": {"file": needle.file, "line": needle.line},
        "answer": answer,
        "_meta": {"model": model, "usage": usage or {}, "single_request": True},
    }
