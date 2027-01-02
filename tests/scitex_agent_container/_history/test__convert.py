"""Tests for converting a session with an external, pinned program.

The converter here is a small real program with the same call shape, so these
tests cover what sac does around it. The formats are txcript's own business.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scitex_agent_container._history import (
    HistoryError,
    check_converter,
    convert_history,
    shorten_history,
)

SESSION = "01a28732-0f9d-7bf1-9f5c-c203724e4732"
COPY = """#!/bin/sh
# continue ID --from X --with Y --out DIR
mkdir -p "$8/project"
cat $(find "$HOME" -name '*.jsonl') > "$8/project/$2.jsonl"
"""


def _program(folder: Path, body: str) -> tuple[Path, str]:
    path = folder / "converter"
    path.write_text(body)
    path.chmod(0o755)
    return path, hashlib.sha256(body.encode()).hexdigest()


@pytest.fixture
def codex_session(tmp_path: Path) -> Path:
    records = [
        {"type": "session_meta", "payload": {"id": SESSION}},
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "hello"}],
            },
        },
    ]
    path = tmp_path / f"rollout-2026-{SESSION}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records) + '{"half')
    return path


def test_converted_session_lands_under_out(codex_session: Path, tmp_path: Path):
    # Arrange
    program, digest = _program(tmp_path, COPY)
    out = tmp_path / "projects"
    # Act
    done = convert_history(
        codex_session, "claude", out, converter=program, sha256=digest
    )
    # Assert
    assert done.path == out / "project" / f"{SESSION}.jsonl"


def test_half_written_last_line_is_left_out(codex_session: Path, tmp_path: Path):
    # Arrange
    program, digest = _program(tmp_path, COPY)
    # Act
    done = convert_history(
        codex_session, "claude", tmp_path / "o", converter=program, sha256=digest
    )
    # Assert
    assert '{"half' not in done.path.read_text()


def test_only_the_owner_can_read_the_copy(codex_session: Path, tmp_path: Path):
    # Arrange
    program, digest = _program(tmp_path, COPY)
    # Act
    done = convert_history(
        codex_session, "claude", tmp_path / "o", converter=program, sha256=digest
    )
    # Assert
    assert done.path.stat().st_mode & 0o777 == 0o600


def test_source_is_not_changed(codex_session: Path, tmp_path: Path):
    # Arrange
    program, digest = _program(tmp_path, COPY)
    before = codex_session.read_bytes()
    # Act
    convert_history(
        codex_session, "claude", tmp_path / "o", converter=program, sha256=digest
    )
    # Assert
    assert codex_session.read_bytes() == before


def test_existing_session_is_not_replaced(codex_session: Path, tmp_path: Path):
    # Arrange
    program, digest = _program(tmp_path, COPY)
    there = tmp_path / "o" / "project" / f"{SESSION}.jsonl"
    there.parent.mkdir(parents=True)
    there.write_text("mine")
    # Act
    refusal = pytest.raises(HistoryError, match="not replaced")
    # Assert
    with refusal:
        convert_history(
            codex_session, "claude", tmp_path / "o", converter=program, sha256=digest
        )


def test_same_harness_is_refused(codex_session: Path, tmp_path: Path):
    # Arrange
    program, digest = _program(tmp_path, COPY)
    # Act
    refusal = pytest.raises(HistoryError, match="already a codex session")
    # Assert
    with refusal:
        convert_history(
            codex_session, "codex", tmp_path / "o", converter=program, sha256=digest
        )


def test_converter_failure_is_reported(codex_session: Path, tmp_path: Path):
    # Arrange
    program, digest = _program(tmp_path, "#!/bin/sh\necho broken >&2\nexit 3\n")
    # Act
    refusal = pytest.raises(HistoryError, match="exit 3.*broken")
    # Assert
    with refusal:
        convert_history(
            codex_session, "claude", tmp_path / "o", converter=program, sha256=digest
        )


def test_another_program_is_refused(tmp_path: Path):
    # Arrange
    program, _ = _program(tmp_path, COPY)
    # Act
    refusal = pytest.raises(HistoryError, match="sha256")
    # Assert
    with refusal:
        check_converter(program)


def test_missing_converter_says_where_to_get_it(tmp_path: Path):
    # Arrange
    path = tmp_path / "absent"
    # Act
    refusal = pytest.raises(HistoryError, match="github.com/skillsynchq/txcript")
    # Assert
    with refusal:
        check_converter(path)


def test_workdir_chooses_the_folder_claude_code_looks_in(
    codex_session: Path, tmp_path: Path
):
    # Arrange
    program, digest = _program(tmp_path, COPY)
    out = tmp_path / "projects"
    workdir = Path("/data/repo/.worktrees/agent")
    # Act
    done = convert_history(
        codex_session,
        "claude",
        out,
        workdir=workdir,
        converter=program,
        sha256=digest,
    )
    # Assert
    assert done.path == out / "-data-repo--worktrees-agent" / f"{SESSION}.jsonl"


def test_a_line_separator_inside_a_text_does_not_split_its_record(tmp_path: Path):
    # Arrange -- U+2028 may stand unescaped in JSON; only a newline ends a record.
    line = json.dumps(
        {"type": "user", "message": {"content": "one\u2028two"}}, ensure_ascii=False
    )
    session = tmp_path / f"{SESSION}.jsonl"
    session.write_text(line + "\n", encoding="utf-8")
    # Act
    short = shorten_history(session)
    # Assert
    assert short.lines == [line]
