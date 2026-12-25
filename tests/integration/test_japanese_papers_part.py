"""The build step that proves an image can turn papers into PDF files.

The step runs for real; the TeX programs are small scripts, because the
machines that run the tests have no TeX.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

_PART = (
    Path(__file__).resolve().parents[2]
    / "src/scitex_agent_container/containers/parts/japanese-papers.sh"
)
_TEXMF = "/usr/local/share/texmf"
_PROGRAMS = {
    "mktexlsr": "exit 0",
    "latexmk": 'for paper; do :; done; [ "$paper" != "$BROKEN" ]',
    "pdftotext": """[ "$1" != "$BROKEN" ] || exit 0
case $1 in
    english.pdf) echo "The quick brown fox" ;;
    japanese.pdf) echo "日本語の論文、脳波" ;;
esac""",
}


@pytest.fixture
def run_part(tmp_path):
    """Run the step with one paper, or the text of one PDF, broken."""
    programs = tmp_path / "bin"
    programs.mkdir()
    for name, body in _PROGRAMS.items():
        (programs / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (programs / name).chmod(0o755)
    part = tmp_path / "part.sh"
    text = _PART.read_text(encoding="utf-8")
    part.write_text(text.replace(_TEXMF, str(tmp_path / "texmf")), encoding="utf-8")

    def run(broken: str) -> int:
        path = f"{programs}{os.pathsep}{os.environ['PATH']}"
        env = {"PATH": path, "TMPDIR": str(tmp_path), "BROKEN": broken}
        done = subprocess.run(
            ["sh", str(part)], env=env, capture_output=True, timeout=30, check=False
        )
        return done.returncode

    return run


@pytest.mark.parametrize(
    ("broken", "status"),
    [
        ("nothing", 0),
        ("english.tex", 1),
        ("english.pdf", 1),
        ("japanese.tex", 1),
        ("japanese.pdf", 1),
    ],
)
def test_the_build_stops_when_one_paper_is_broken(run_part, broken, status):
    # Arrange
    run = run_part
    # Act
    returned = run(broken)
    # Assert
    assert returned == status
