# RepoMemory — The Agent That Never Compacts

**Point it at an entire repository. It reads all of it — every file, every
line, plus the full git history — in ONE SubQ Savant request, then audits
the codebase with `file:line` evidence for every claim.**

No chunking. No embeddings. No RAG. No context compaction. The model
simply *sees the whole thing*, because Savant's context window is
4 million tokens.

Built for the [Subquadratic Contextmaxxing Competition](https://subq.ai/contextmax)
(#BuiltWithSavant #contest).

## Why long context is the whole product

Coding agents normally survive big repositories by *not* reading them:
they chunk files, embed them, retrieve a handful of fragments, and
reconstruct the rest. That works until the answer depends on a chain that
crosses five files — an auth check in middleware, a permission flag set in
a migration, a token minted in a worker, a route that skips all three.
Retrieval decides in advance which files the model may see; the one file
that matters is exactly the one that gets dropped.

RepoMemory removes the retrieval step entirely:

1. `pack` walks the repository, skips binaries/vendor/generated files,
   numbers every line, and prepends the full `git log --stat` history.
2. The complete payload — routinely hundreds of thousands to millions of
   tokens — goes to **SubQ Savant (`subq-savant-1.4`) in a single
   request** via the OpenAI-compatible API at `https://api.subq.ai/v1`.
3. Savant traces complete cross-file chains (entry points → auth → data
   flow → permission checkpoints) and returns structured JSON where every
   finding cites real `file:line` evidence from the numbered source.
4. `report` renders that JSON as a single-file HTML report.
5. `needle` proves the context is real: it plants a random synthetic
   marker at a random line of a random file and asks Savant to find it in
   the same whole-repo payload. A retrieval pipeline can miss the chunk;
   a model holding the entire repo cannot.

A short-context model + RAG cannot reproduce this: the audit's value is
precisely the joins *between* files that no single retrieved fragment
contains.

## How it uses Savant

- **Model:** `subq-savant-1.4` (override with `SUBQ_MODEL`)
- **Endpoint:** `https://api.subq.ai/v1/chat/completions`
  (override with `SUBQ_BASE_URL`), Bearer auth from `SUBQ_API_KEY`
- **One request per command.** `audit`, `ask`, and `needle` each send the
  entire packed repository exactly once. The audit JSON records
  `_meta.usage` (real prompt-token count from the API), `_meta.packed`
  (files/chars/estimated tokens), and `single_request: true`,
  `chunking: "none"`, `retrieval: "none"` so the long-context usage is
  auditable from the output itself.
- The API key is read from the environment only — never hard-coded,
  never logged, never committed (see `.env.example`).

## Install

Requires Python 3.10+. Zero third-party dependencies.

```bash
git clone https://github.com/JamorantAi/repomemory
cd repomemory
pip install -e .          # or just use PYTHONPATH=src
export SUBQ_API_KEY=...   # create a key at https://console.subq.ai
```

## Usage

```bash
# 1. Pack a repo and see how big the single request will be (offline)
repomemory pack /path/to/repo

# 2. Whole-repo audit -> structured JSON + HTML report (one Savant request)
repomemory audit /path/to/repo --out audit.json --html report.html

# 3. Ask anything about the codebase; citations are forced
repomemory ask /path/to/repo "Trace how a request is authenticated, end to end."

# 4. Re-render a report from a saved audit (offline)
repomemory report audit.json --out report.html

# 5. Needle test: bury a random marker, ask Savant to find it
repomemory needle /path/to/repo

# Offline demo of the full pipeline (no key needed, clearly labelled mock)
repomemory audit /path/to/repo --mock --out examples/demo-output.json \
    --html examples/demo-report.html
```

Real `pack` output for the demo target below:

```json
{
  "root": "https://github.com/encode/django-rest-framework",
  "files_packed": 382,
  "files_skipped": 206,
  "total_chars": 4498521,
  "estimated_tokens": 1124630,
  "git_history_included": false
}
```

The audit JSON contains `overview`, `entry_points`, `auth_chain`,
`data_flow`, `permission_checkpoints`, `risks` (with severity and fix),
`dead_code_candidates`, and `fix_order` — every item carrying
`file:line` evidence.

## Demo — real Savant run

Target: [encode/django-rest-framework](https://github.com/encode/django-rest-framework)
(Django REST framework 3.18.3), packed whole and audited in **one**
`subq-savant-1.4` request. Real numbers from the API's usage field
(`_meta.usage` in `examples/demo-output.json`), not estimates:

- **382 files** packed (206 skipped: binaries/generated), 4,498,521 chars
- **1,310,320 prompt tokens** in a single request — no chunking, no RAG
- Audit returned 9 entry points, an 11-step auth chain, 12 data-flow
  steps, 12 permission checkpoints and 9 evidenced risks, every claim
  citing `file:line`
- **Needle test passed**: a random marker planted at
  `tests/test_relations_hyperlink.py:59` in the same-size payload
  (1,310,031 prompt tokens) was found with exact file, line and value —
  see `examples/needle-result.json`

`examples/demo-report.html` is the rendered audit (open it in a browser;
the header shows the real file and prompt-token counts),
`examples/demo-output.json` is its source, and
`examples/needle-result.json` is the needle proof. The demo payload is
the packed working tree; git-history inclusion (`git log --stat`, on by
default, `--no-git` to disable) is exercised by the test suite.

## Tests

```bash
PYTHONPATH=src python3 tests/test_pack.py     # plain, no pytest needed
PYTHONPATH=src python3 -m pytest tests/ -q    # or with pytest
```

Tests cover packing/line-numbering/skip rules, needle planting and
scoring, and mock audit + HTML rendering — all offline.

## Project layout

```
src/repomemory/
  pack.py     repository packing, line numbering, token estimate, git history
  savant.py   SubQ Savant client (OpenAI-compatible, stdlib only)
  audit.py    audit/ask prompts, structured-JSON parsing, offline mock
  report.py   single-file HTML report renderer
  needle.py   needle-in-a-repo long-context verification
  cli.py      pack / audit / ask / report / needle subcommands
examples/     demo audit JSON + HTML report
tests/        offline tests
```

## License

MIT
