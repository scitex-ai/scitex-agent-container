"""Which models answered in the last 7 days, from the conversation files.

Claude Code and Codex write every answer into a JSONL file. The files are large,
so a run reads only the lines added since the run before; what was counted is
kept in one JSON file. That file is a cache: delete it and the next run reads
the conversation files again.

An answer is counted once. Claude Code writes one answer into several lines and
into copied conversations, all with the same message id. Codex repeats its last
token count when nothing new happened; the running total is then the same.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import scitex_logging as slogging

from .files import epoch, write_file

logger = slogging.getLogger(__name__)

DAY = 86400
WEEK = 7 * DAY
SAVE_EVERY = 30  # seconds; the first run reads for minutes
_FORMAT = 1
_PATTERNS = (
    ("claude", ".claude/projects/*/*.jsonl"),
    ("claude", ".claude/projects/*/*/subagents/*.jsonl"),
    ("codex", ".codex/sessions/*/*/*/*.jsonl"),
)


def default_homes(home: Path) -> list[Path]:
    """This user's home, and the homes of the agents that sac keeps here."""
    from ..._state.host_scratch import (
        SCRATCH_AGENTS_SUBDIR,
        ScratchRootError,
        resolve_scratch_root,
    )

    try:
        root = resolve_scratch_root().root
    except ScratchRootError as exc:
        logger.warning("Agents' conversations are not counted: %s", exc)
        root = None
    if root is None:
        return [home]
    agents = root.joinpath(*SCRATCH_AGENTS_SUBDIR)
    return [home, *sorted(agents.glob("*/overlay/upper/home/agent"))]


def count_models(homes: list[Path], cache: Path, now: float) -> tuple[list[dict], dict]:
    """Return ``(models, files)``: answers per model, most output first."""
    counted = _Counted(cache, now)
    recent, unread = set(), 0
    saved = time.monotonic()
    for kind, path in _files(homes):
        try:
            if now - path.stat().st_mtime >= WEEK:
                continue
            counted.read(kind, path)
            recent.add(str(path))
        except OSError as exc:
            unread += 1
            logger.warning("Conversation not read (%s): %s", type(exc).__name__, path)
        if time.monotonic() - saved > SAVE_EVERY:
            counted.save()
            saved = time.monotonic()
    # A file that grows again after a week is read from its start; its old
    # answers are then too old to count.
    counted.files = {path: at for path, at in counted.files.items() if path in recent}
    counted.save()
    return counted.models(), {"read": len(recent), "unread": unread}


def _files(homes):
    seen = set()
    for home in homes:
        for kind, pattern in _PATTERNS:
            for path in home.glob(pattern):
                if path not in seen:
                    seen.add(path)
                    yield kind, path


class _Counted:
    """``files``: path -> [offset, model]; ``answers``: id -> [time, model, output]."""

    def __init__(self, cache: Path, now: float):
        self.cache, self.oldest, self.now = cache, now - WEEK - DAY, now
        self.files: dict[str, list] = {}
        self.answers: dict[str, list] = {}
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("format") == _FORMAT:
            self.files, self.answers = data["files"], data["answers"]
        else:
            logger.warning("Counting again from the start, cache not usable: %s", cache)

    def read(self, kind: str, path: Path) -> None:
        """Count the complete lines that were added since the last run."""
        offset, model = self.files.get(str(path), (0, ""))
        size = path.stat().st_size
        if size == offset:
            return
        if size < offset:  # another file under the same name
            offset, model = 0, ""
        with path.open("rb") as stream:
            stream.seek(offset)
            for line in stream:
                if not line.endswith(b"\n"):
                    break  # still being written
                offset += len(line)
                if kind == "claude":
                    self._claude_line(line)
                else:
                    model = self._codex_line(line, model, f"{path}:{offset}")
        self.files[str(path)] = [offset, model]

    def _claude_line(self, line: bytes) -> None:
        if b'"usage"' not in line or b'"assistant"' not in line:
            return
        record = _record(line)
        said = record.get("message")
        if record.get("type") == "assistant" and isinstance(said, dict):
            stamp = record.get("timestamp")
            self._add(said.get("id"), stamp, said.get("model"), said.get("usage"))

    def _codex_line(self, line: bytes, model: str, place: str) -> str:
        """Count one line and return the model that holds for the next one."""
        if b'"turn_context"' not in line and b'"token_count"' not in line:
            return model
        record = _record(line)
        payload = record.get("payload")
        if not isinstance(payload, dict):
            return model
        if record.get("type") == "turn_context":
            return payload.get("model") or model
        info = payload.get("info")
        if payload.get("type") == "token_count" and isinstance(info, dict):
            total = info.get("total_token_usage")
            name = json.dumps(total, sort_keys=True) if total else place
            key = hashlib.sha256(name.encode()).hexdigest()[:24]
            self._add(key, record.get("timestamp"), model, info.get("last_token_usage"))
        return model

    def _add(self, key, stamp, model, usage) -> None:
        # Names such as "<synthetic>" are messages of the program, not answers.
        if not isinstance(model, str) or not model or model.startswith("<"):
            return
        when = epoch(stamp)
        if not key or not isinstance(usage, dict) or when is None or when < self.oldest:
            return
        output = usage.get("output_tokens") or 0
        old = self.answers.get(key)
        if old:
            when, output = min(when, old[0]), max(output, old[2])
        self.answers[key] = [when, model, output]

    def save(self) -> None:
        self.answers = {k: v for k, v in self.answers.items() if v[0] >= self.oldest}
        data = {"format": _FORMAT, "files": self.files, "answers": self.answers}
        write_file(
            self.cache, json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        )

    def models(self) -> list[dict]:
        total: dict[str, dict] = {}
        for when, model, output in self.answers.values():
            if when <= self.now - WEEK:
                continue
            row = total.setdefault(
                model,
                {"model": model, "output_tokens": 0, "answers": 0, "answers_24h": 0},
            )
            row["output_tokens"] += output
            row["answers"] += 1
            row["answers_24h"] += when > self.now - DAY
        return sorted(total.values(), key=lambda row: -row["output_tokens"])


def _record(line: bytes) -> dict:
    try:
        record = json.loads(line)
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


__all__ = ["count_models", "default_homes"]
