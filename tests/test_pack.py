"""Offline tests for packing, needle planting/scoring, and reporting.

Run with:  PYTHONPATH=src python3 -m pytest tests/ -q
or plain:  PYTHONPATH=src python3 tests/test_pack.py
No API key or network needed.
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from repomemory.audit import mock_audit
from repomemory.needle import MARKER_NAME, plant_needle, score_needle
from repomemory.pack import estimate_tokens, pack_repo
from repomemory.report import render_report


def _sample_repo(root: Path) -> Path:
    (root / "app.py").write_text(
        "from auth import login\n\ndef main():\n    return login()\n",
        encoding="utf-8",
    )
    (root / "auth.py").write_text(
        "def login():\n    return 'ok'\n", encoding="utf-8"
    )
    (root / "node_modules").mkdir()
    (root / "node_modules" / "junk.js").write_text("x" * 5000, encoding="utf-8")
    (root / "logo.png").write_bytes(b"\x89PNG\x00\x01\x02")
    return root


def test_pack_numbers_lines_and_skips_junk():
    with tempfile.TemporaryDirectory() as tmp:
        packed = pack_repo(_sample_repo(Path(tmp)), include_git_history=False)
        paths = {f.path for f in packed.files}
        assert paths == {"app.py", "auth.py"}, paths
        assert "   1 | from auth import login" in packed.text
        assert "===== FILE: auth.py (2 lines) =====" in packed.text
        assert packed.estimated_tokens == estimate_tokens(packed.text)
        assert packed.summary()["files_packed"] == 2


def test_needle_plant_and_score():
    with tempfile.TemporaryDirectory() as tmp:
        packed = pack_repo(_sample_repo(Path(tmp)), include_git_history=False)
        needle = plant_needle(packed, seed=42)
        assert MARKER_NAME in needle.payload
        assert needle.token in needle.payload
        assert needle.file in {"app.py", "auth.py"}
        assert needle.line >= 1
        good = score_needle(
            needle, f"FILE: {needle.file}\nLINE: {needle.line}\nVALUE: {needle.token}"
        )
        assert good["passed"] and good["file_found"]
        bad = score_needle(needle, "I could not find it.")
        assert not bad["passed"]


def test_mock_audit_and_report_render():
    with tempfile.TemporaryDirectory() as tmp:
        packed = pack_repo(_sample_repo(Path(tmp)), include_git_history=False)
        audit = mock_audit(packed)
        assert audit["_meta"]["mock"] is True
        html_text = render_report(audit)
        assert "RepoMemory audit" in html_text
        assert "Mock output" in html_text
        assert "chunking / RAG" in html_text


if __name__ == "__main__":
    test_pack_numbers_lines_and_skips_junk()
    test_needle_plant_and_score()
    test_mock_audit_and_report_render()
    print("all tests passed")
