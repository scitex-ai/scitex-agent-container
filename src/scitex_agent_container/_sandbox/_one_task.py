"""How each harness works on ONE task and ends: ``sac sandbox exec-agent``.

Both read the task on stdin and print JSON. Claude Code prints one closing
record; Codex (``codex exec --json``) prints a line for every event. Here the
Codex events become a record of the same shape, so the caller knows only one.

Codex 0.179.0 ends with ``turn.completed`` and the token counts, or with
``turn.failed`` and a message. It reports neither the model nor the time.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

__all__ = [
    "CODEX_EXEC_ARGS",
    "ONE_TASK_ATTR",
    "conversation_dir",
    "harness_of",
    "closing_record",
    "set_one_task",
]

#: Claude Code: answer one prompt (from stdin), print one JSON record, end.
_CLAUDE_FLAGS = ("--print", "--output-format=json")
#: Codex: the same. The task folder is no git repository, which it wants by default.
CODEX_EXEC_ARGS = ("exec", "--json", "--skip-git-repo-check")
#: The task file, set on the one-time instance; read where the Codex command
#: line is made.
ONE_TASK_ATTR = "_one_task"


def harness_of(config: Any) -> str:
    """``anthropic``, ``codex``, or another harness, which cannot do this."""
    from ..config._harness_lookup import canonical_harness

    return canonical_harness(str(getattr(config, "harness", "") or ""))


def set_one_task(config: Any, task_file: str) -> None:
    """Make ``config`` work on ``task_file`` and end, instead of opening a screen."""
    from ..config._types import StartupCommand

    config.claude.session = "fresh"
    if harness_of(config) == "codex":
        # sac's Codex starter opens the file: in a sealed run the startup steps
        # of Codex have a shell of their own.
        setattr(config, ONE_TASK_ATTR, task_file)
        return
    config.claude.flags = [*(config.claude.flags or []), *_CLAUDE_FLAGS]
    # The last startup step: Claude Code, which follows, reads it on stdin.
    config.startup_commands = [
        *(config.startup_commands or []),
        StartupCommand(command=f"exec < {task_file}"),
    ]


def conversation_dir(config: Any, home: Path, state_dir: Path) -> Path:
    """The folder that holds nothing but the conversation; never the login."""
    if harness_of(config) == "codex":
        return state_dir / "codex-home" / "sessions"
    return home / ".claude" / "projects"


def _records(text: str) -> list[dict]:
    """Every JSON object that stands on its own line."""
    found = []
    for line in text.splitlines():
        # stx-allow: fallback (reason: a startup command may print other lines)
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            found.append(record)
    return found


def _codex_record(events: list[dict], model: str) -> dict:
    """The Codex events as one closing record; ``{}`` when the turn never ended."""
    said, failed, tokens, turns = "", "", {}, 0
    for event in events:
        kind = event.get("type")
        if kind == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                said = str(item.get("text") or "")
        elif kind == "turn.completed":
            turns += 1
            failed = ""
            for name, count in (event.get("usage") or {}).items():
                if isinstance(count, int):
                    tokens[name] = tokens.get(name, 0) + count
        elif kind == "turn.failed":
            turns += 1
            error = event.get("error") or {}
            failed = str(error.get("message") or "the turn failed")
    if not turns:
        return {}
    return {
        "type": "result",
        "is_error": bool(failed),
        "result": failed or said,
        "num_turns": turns,
        "modelUsage": {model: tokens},
    }


def closing_record(config: Any, text: str) -> dict:
    """What the harness reported at its end; ``{}`` when it did not get there."""
    records = _records(text)
    if harness_of(config) == "codex":
        return _codex_record(records, str(getattr(config.claude, "model", "") or ""))
    results = [r for r in records if r.get("type") == "result"]
    return results[-1] if results else {}
