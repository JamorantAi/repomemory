"""Whole-repo audit and Q&A on top of a single Savant request.

Both entry points send the *entire* packed repository every time. That is
the experiment: with a 4M-token window there is no retrieval step deciding
which files the model is allowed to see, so cross-file chains (auth,
permissions, data flow) can be traced end to end with ``file:line``
evidence instead of reconstructed from retrieved fragments.
"""

from __future__ import annotations

import json
import re

from .pack import PackedRepo
from .savant import SavantClient, SavantError

AUDIT_SYSTEM = (
    "You are RepoMemory, a codebase auditor with the complete repository in "
    "context. You never guess: every factual claim cites file:line evidence "
    "from the numbered source you were given. You output only valid JSON."
)

AUDIT_PROMPT = """\
Audit this entire repository. Trace complete cross-file chains rather than
summarising file by file. Respond with a single JSON object, no markdown
fences, matching exactly this schema:

{
  "overview": "2-3 sentence summary of what this codebase is",
  "entry_points": [
    {"path": "file:line", "description": "how execution/requests enter here"}
  ],
  "auth_chain": [
    {"step": "what happens", "evidence": "file:line", "notes": "details"}
  ],
  "data_flow": [
    {"step": "what happens", "evidence": "file:line", "notes": "details"}
  ],
  "permission_checkpoints": [
    {"location": "file:line", "what_it_guards": "...", "bypass_risk": "low|medium|high"}
  ],
  "risks": [
    {"title": "...", "severity": "low|medium|high|critical",
     "evidence": "file:line", "explanation": "...", "fix": "..."}
  ],
  "dead_code_candidates": [
    {"location": "file:line", "reason": "why it looks unreachable/unused"}
  ],
  "fix_order": ["first thing to fix, with file:line", "second", "..."]
}

Rules:
- Every evidence/location value must be a real file:line from the source.
- If a section does not apply (e.g. no auth), return an empty list for it
  and say so in "overview".
- Prefer fewer, well-evidenced findings over long speculative lists.
"""

ASK_SYSTEM = (
    "You are RepoMemory, answering questions about a codebase you hold in "
    "full. Every claim cites file:line evidence. If the answer is not in "
    "the repository, say so plainly instead of guessing."
)


def _extract_json(text: str) -> dict:
    """Parse the model's JSON, tolerating stray prose or code fences."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
    raise SavantError(
        "model did not return parseable JSON; raw reply saved for inspection"
    )


def run_audit(packed: PackedRepo, client: SavantClient) -> dict:
    """One request: whole repo in, structured audit JSON out."""
    response = client.chat(
        system=AUDIT_SYSTEM,
        user=AUDIT_PROMPT + "\n\n" + packed.text,
    )
    try:
        audit = _extract_json(response.content)
    except SavantError:
        audit = {"overview": response.content, "parse_error": True}
    audit["_meta"] = {
        "model": response.model,
        "usage": response.usage,
        "packed": packed.summary(),
        "single_request": True,
        "chunking": "none",
        "retrieval": "none",
    }
    return audit


def run_ask(packed: PackedRepo, question: str, client: SavantClient) -> dict:
    """Answer a question against the whole repo, with forced citations."""
    prompt = (
        "Answer the question using the complete repository below. "
        "Cite file:line evidence for every claim. Structure the answer as: "
        "direct answer first, then the evidence chain.\n\n"
        f"QUESTION: {question}\n\n" + packed.text
    )
    response = client.chat(system=ASK_SYSTEM, user=prompt)
    return {
        "question": question,
        "answer": response.content,
        "_meta": {
            "model": response.model,
            "usage": response.usage,
            "packed": packed.summary(),
            "single_request": True,
        },
    }


# --------------------------------------------------------------------------
# Offline mock: lets anyone run the full CLI (and the report renderer)
# without an API key. Clearly labelled; never presented as a real result.
# --------------------------------------------------------------------------

def mock_audit(packed: PackedRepo) -> dict:
    first = packed.files[0].path if packed.files else "README.md"
    return {
        "overview": (
            "[MOCK — no Savant call was made] Offline placeholder audit for "
            f"{packed.summary()['files_packed']} packed files "
            f"(~{packed.estimated_tokens:,} estimated tokens). "
            "Set SUBQ_API_KEY and re-run without --mock for the real audit."
        ),
        "entry_points": [
            {"path": f"{first}:1", "description": "[mock] entry point placeholder"}
        ],
        "auth_chain": [],
        "data_flow": [],
        "permission_checkpoints": [],
        "risks": [
            {
                "title": "[mock] placeholder risk",
                "severity": "low",
                "evidence": f"{first}:1",
                "explanation": "Generated offline to exercise the report renderer.",
                "fix": "Run a real audit with SUBQ_API_KEY set.",
            }
        ],
        "dead_code_candidates": [],
        "fix_order": ["[mock] run the real audit"],
        "_meta": {
            "model": "mock",
            "usage": {},
            "packed": packed.summary(),
            "single_request": True,
            "mock": True,
        },
    }
