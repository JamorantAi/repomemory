"""Pack an entire repository into a single long-context prompt.

RepoMemory's whole point is that nothing is chunked, embedded, or retrieved:
the model receives the complete codebase (plus git history, when present) in
one request, with every line numbered so answers can cite ``file:line``
evidence. This module builds that payload deterministically.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

# Directories that never contain first-party source worth auditing.
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    "dist", "build", "target", ".next", ".nuxt", "vendor", ".idea",
    ".vscode", "coverage", ".pytest_cache", ".mypy_cache",
}

# Binary / generated extensions skipped by suffix.
SKIP_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".pdf",
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar", ".exe", ".dll",
    ".so", ".dylib", ".o", ".a", ".class", ".jar", ".war", ".pyc",
    ".mp3", ".mp4", ".mov", ".avi", ".wav", ".woff", ".woff2", ".ttf",
    ".eot", ".otf", ".db", ".sqlite", ".sqlite3", ".bin", ".dat",
    ".lock", ".min.js", ".min.css", ".map",
}

MAX_FILE_BYTES = 1_000_000  # skip individual files larger than ~1 MB


@dataclass
class PackedFile:
    path: str          # repo-relative POSIX path
    lines: int
    chars: int


@dataclass
class PackedRepo:
    root: str
    text: str                       # the full numbered payload
    files: list[PackedFile] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    git_log: str = ""

    @property
    def total_chars(self) -> int:
        return len(self.text)

    @property
    def estimated_tokens(self) -> int:
        return estimate_tokens(self.text)

    def summary(self) -> dict:
        return {
            "root": self.root,
            "files_packed": len(self.files),
            "files_skipped": len(self.skipped),
            "total_chars": self.total_chars,
            "estimated_tokens": self.estimated_tokens,
            "git_history_included": bool(self.git_log),
        }


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token for code-heavy text).

    Deliberately dependency-free; the exact count comes back from the API's
    usage field after a real call.
    """
    return max(1, round(len(text) / 4))


def _is_probably_text(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            chunk = fh.read(8192)
    except OSError:
        return False
    if b"\x00" in chunk:
        return False
    try:
        chunk.decode("utf-8")
    except UnicodeDecodeError:
        # Tolerate a truncated multi-byte char at the chunk boundary.
        try:
            chunk.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            if exc.start < len(chunk) - 4:
                return False
    return True


def _git_log(root: Path, max_commits: int = 500) -> str:
    """Return `git log --stat` output, or '' when root is not a git repo."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "log", f"-{max_commits}",
             "--date=short", "--pretty=format:%h %ad %an %s", "--stat"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def iter_repo_files(root: Path):
    """Yield (relative_posix_path, absolute_path) for packable files, sorted."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            abspath = Path(dirpath) / name
            rel = abspath.relative_to(root).as_posix()
            yield rel, abspath


def pack_repo(root: str | Path, include_git_history: bool = True) -> PackedRepo:
    """Build the single-request payload for the repository at ``root``.

    Every file is emitted as::

        ===== FILE: path/to/file.py (123 lines) =====
           1 | first line
           2 | second line

    so the model can cite exact ``file:line`` evidence for every claim.
    """
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"not a directory: {root}")

    packed = PackedRepo(root=str(root), text="")
    sections: list[str] = []

    git_log = _git_log(root) if include_git_history else ""
    packed.git_log = git_log
    if git_log:
        sections.append(
            "===== GIT HISTORY (git log --stat, newest first) =====\n"
            + git_log
            + "\n===== END GIT HISTORY =====\n"
        )

    for rel, abspath in iter_repo_files(root):
        if abspath.suffix.lower() in SKIP_SUFFIXES or rel.endswith(".min.js"):
            packed.skipped.append(rel)
            continue
        try:
            if abspath.stat().st_size > MAX_FILE_BYTES:
                packed.skipped.append(rel)
                continue
        except OSError:
            packed.skipped.append(rel)
            continue
        if not _is_probably_text(abspath):
            packed.skipped.append(rel)
            continue
        try:
            content = abspath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            packed.skipped.append(rel)
            continue

        lines = content.splitlines()
        width = max(4, len(str(len(lines))))
        numbered = "\n".join(
            f"{i:>{width}} | {line}" for i, line in enumerate(lines, start=1)
        )
        sections.append(
            f"===== FILE: {rel} ({len(lines)} lines) =====\n{numbered}\n"
            f"===== END FILE: {rel} =====\n"
        )
        packed.files.append(
            PackedFile(path=rel, lines=len(lines), chars=len(content))
        )

    header = (
        "You are given the COMPLETE contents of a code repository"
        + (" and its git history" if git_log else "")
        + f" ({len(packed.files)} files). Every line is numbered. "
        "Cite evidence as file:line for every claim you make.\n\n"
    )
    packed.text = header + "\n".join(sections)
    return packed
