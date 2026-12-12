"""Minimal client for SubQ Savant (OpenAI-compatible chat completions).

The API key is read from the ``SUBQ_API_KEY`` environment variable and is
never hard-coded, logged, or written to disk. Only the Python standard
library is used, so the tool runs anywhere Python 3.10+ does.

Savant's 4M-token context window is what makes RepoMemory possible: the
entire packed repository goes out in a single request — no chunking, no
embeddings, no retrieval step that could drop the one file that matters.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://api.subq.ai/v1"
DEFAULT_MODEL = "subq-savant-1.4"


class SavantError(RuntimeError):
    """Raised for missing keys, HTTP errors, and malformed responses."""


@dataclass
class SavantResponse:
    content: str
    model: str
    usage: dict


class SavantClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int = 1800,
    ) -> None:
        self.api_key = api_key or os.environ.get("SUBQ_API_KEY", "")
        self.base_url = (
            base_url or os.environ.get("SUBQ_BASE_URL", DEFAULT_BASE_URL)
        ).rstrip("/")
        self.model = model or os.environ.get("SUBQ_MODEL", DEFAULT_MODEL)
        self.timeout = timeout

    def require_key(self) -> None:
        if not self.api_key:
            raise SavantError(
                "SUBQ_API_KEY is not set. Register at https://console.subq.ai, "
                "create an API key, then run:  export SUBQ_API_KEY=...  "
                "(never commit the key to the repository). "
                "Use --mock to try the CLI offline without a key."
            )

    def chat(self, system: str, user: str) -> SavantResponse:
        """Send one chat-completions request and return the reply text."""
        self.require_key()
        # Streaming keeps the connection alive while Savant processes a
        # million-token prompt; a non-streaming request can sit silent for
        # minutes and get dropped by intermediaries before the reply.
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                ctype = resp.headers.get("Content-Type", "")
                if "text/event-stream" in ctype:
                    return self._read_stream(resp)
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise SavantError(f"Savant API HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            raise SavantError(f"Savant API unreachable: {exc}") from exc

        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise SavantError(f"unexpected Savant response shape: {body!r:.500}") from exc
        return SavantResponse(
            content=content,
            model=body.get("model", self.model),
            usage=body.get("usage", {}),
        )

    def _read_stream(self, resp) -> SavantResponse:
        """Accumulate an OpenAI-style SSE stream into one response."""
        parts: list[str] = []
        model = self.model
        usage: dict = {}
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue
            model = chunk.get("model", model)
            if chunk.get("usage"):
                usage = chunk["usage"]
            for choice in chunk.get("choices", []):
                delta = choice.get("delta") or choice.get("message") or {}
                if delta.get("content"):
                    parts.append(delta["content"])
        content = "".join(parts)
        if not content:
            raise SavantError("Savant stream ended with no content")
        return SavantResponse(content=content, model=model, usage=usage)
