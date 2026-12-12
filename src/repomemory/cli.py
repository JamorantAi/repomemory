"""RepoMemory command-line interface.

Subcommands:
  pack    pack a repository and report size / estimated tokens (offline)
  audit   whole-repo audit in one Savant request -> structured JSON
  ask     question against the whole repo, file:line citations forced
  report  render an audit JSON file as a single-file HTML report (offline)
  needle  plant a random marker in the packed repo and ask Savant to find it

audit/ask/needle need SUBQ_API_KEY (see README). audit also accepts --mock
for a fully offline run that exercises packing + reporting end to end.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .audit import mock_audit, run_ask, run_audit
from .needle import ask_needle, plant_needle
from .pack import pack_repo
from .report import render_report, report_from_json_file
from .savant import SavantClient, SavantError


def _write_json(data: dict, out: str | None) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False)
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    else:
        print(text)


def _cmd_pack(args) -> int:
    packed = pack_repo(args.repo, include_git_history=not args.no_git)
    summary = packed.summary()
    if args.out:
        Path(args.out).write_text(packed.text, encoding="utf-8")
        summary["payload_file"] = args.out
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_audit(args) -> int:
    packed = pack_repo(args.repo, include_git_history=not args.no_git)
    print(
        f"packed {packed.summary()['files_packed']} files, "
        f"~{packed.estimated_tokens:,} estimated tokens, one request",
        file=sys.stderr,
    )
    if args.mock:
        audit = mock_audit(packed)
    else:
        audit = run_audit(packed, SavantClient())
    _write_json(audit, args.out)
    if args.html:
        Path(args.html).write_text(render_report(audit), encoding="utf-8")
        print(f"wrote {args.html}", file=sys.stderr)
    return 0


def _cmd_ask(args) -> int:
    packed = pack_repo(args.repo, include_git_history=not args.no_git)
    result = run_ask(packed, args.question, SavantClient())
    print(result["answer"])
    usage = result["_meta"].get("usage") or {}
    if usage:
        print(f"\n[usage: {usage}]", file=sys.stderr)
    return 0


def _cmd_report(args) -> int:
    html_text = report_from_json_file(args.audit_json)
    if args.out:
        Path(args.out).write_text(html_text, encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        print(html_text)
    return 0


def _cmd_needle(args) -> int:
    packed = pack_repo(args.repo, include_git_history=not args.no_git)
    needle = plant_needle(packed, seed=args.seed)
    print(
        f"planted needle in {needle.file}:{needle.line} "
        f"(payload ~{len(needle.payload) // 4:,} estimated tokens)",
        file=sys.stderr,
    )
    if args.plant_only:
        print(json.dumps(
            {"planted": {"file": needle.file, "line": needle.line},
             "note": "offline plant only; no Savant call made"},
            indent=2,
        ))
        return 0
    result = ask_needle(needle, SavantClient())
    _write_json(result, args.out)
    return 0 if result["passed"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repomemory",
        description=(
            "RepoMemory — the coding agent that never compacts. "
            "Whole repository + git history in ONE SubQ Savant request: "
            "no chunking, no RAG, file:line evidence for every claim."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def repo_args(p):
        p.add_argument("repo", help="path to the repository to pack")
        p.add_argument("--no-git", action="store_true",
                       help="exclude git history from the payload")

    p = sub.add_parser("pack", help="pack a repo, report size/tokens (offline)")
    repo_args(p)
    p.add_argument("--out", help="also write the packed payload to this file")
    p.set_defaults(func=_cmd_pack)

    p = sub.add_parser("audit", help="whole-repo audit -> structured JSON")
    repo_args(p)
    p.add_argument("--out", help="write audit JSON here (default: stdout)")
    p.add_argument("--html", help="also render an HTML report here")
    p.add_argument("--mock", action="store_true",
                   help="offline mock audit, no API key needed")
    p.set_defaults(func=_cmd_audit)

    p = sub.add_parser("ask", help="ask a question about the whole repo")
    repo_args(p)
    p.add_argument("question", help="the question to answer with file:line evidence")
    p.set_defaults(func=_cmd_ask)

    p = sub.add_parser("report", help="render audit JSON as HTML (offline)")
    p.add_argument("audit_json", help="audit JSON produced by `repomemory audit`")
    p.add_argument("--out", help="write HTML here (default: stdout)")
    p.set_defaults(func=_cmd_report)

    p = sub.add_parser("needle", help="needle-in-a-repo long-context test")
    repo_args(p)
    p.add_argument("--seed", type=int, default=None,
                   help="seed for reproducible needle placement")
    p.add_argument("--plant-only", action="store_true",
                   help="only plant the needle offline, no Savant call")
    p.add_argument("--out", help="write result JSON here (default: stdout)")
    p.set_defaults(func=_cmd_needle)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except SavantError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (NotADirectoryError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
