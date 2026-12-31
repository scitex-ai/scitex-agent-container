"""Answer the MCP greeting without FastMCP; load FastMCP at the first tool call.

Every running agent keeps one ``sac mcp start`` open, and nearly all of them
only ever greet it (``initialize``, ``tools/list``, ...). FastMCP with its
libraries is about 50 MB of private memory per process, held for that greeting.

The greeting is not written a second time here. A short-lived child runs the
REAL server, is asked the client's own opening request and the parameterless
lists, and its answers are kept on disk under a key that changes with the code,
the library versions and the client's offer. This process repeats those answers.

Every other request starts the real server in this same process: it gets the
greeting again (its second answer to ``initialize`` is dropped) and then the rest
of stdin. No key, no child or no cache also means the real server, as before.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, BinaryIO

__all__ = ["serve_stdio"]

Answers = dict[str, dict[str, Any]]  # method -> {"result": ...} or {"error": ...}

#: Raise it when the stored form changes.
_FORM = 1
#: What a client may send first. Claude Code asks ``server/discover`` before
#: ``initialize`` and goes on with ``initialize`` when the server refuses it.
_OPENINGS = ("server/discover", "initialize")
#: Who the client is changes often (its version) and changes no answer.
_CLIENT_NAMES = ("clientInfo", "io.modelcontextprotocol/clientInfo")
#: The lists a client asks for after the greeting, by announced capability.
_LISTS = {
    "tools": ("tools/list",),
    "prompts": ("prompts/list",),
    "resources": ("resources/list", "resources/templates/list"),
}
_LIBRARIES = ("scitex-agent-container", "fastmcp", "mcp", "pydantic", "pydantic-core")
#: Below the 30 s the agents' clients wait for a server (``MCP_TIMEOUT``).
_RECORD_TIMEOUT_S = 20.0
_KEEP_S = 30 * 24 * 3600
_FULL_SERVER = "from scitex_agent_container._mcp.server import run_full_stdio as r; r()"


def _nameless(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    return {k: _nameless(v) for k, v in value.items() if k not in _CLIENT_NAMES}


def _key(method: str, params: dict[str, Any]) -> str | None:
    """Everything the greeting depends on; ``None`` when a library is missing."""
    try:
        parts: list[Any] = [_FORM, sys.version, *map(version, _LIBRARIES)]
    except PackageNotFoundError:
        return None
    here = Path(__file__).parent
    for path in sorted(here.rglob("*.py")):
        stat = path.stat()
        parts.append((str(path), stat.st_size, stat.st_mtime_ns))
    parts.append(sorted(i for i in os.environ.items() if i[0].startswith("FASTMCP_")))
    parts += [method, _nameless(params)]
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:32]


def _cache_dir() -> Path:
    root = os.environ.get("SCITEX_DIR") or Path.home() / ".scitex"
    return Path(root).expanduser() / "agent-container" / "runtime" / "mcp-greeting"


def _read(path: Path, method: str) -> Answers | None:
    try:
        answers = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    good = isinstance(answers, dict) and isinstance(answers.get(method), dict)
    return answers if good else None


def _write(path: Path, answers: Answers) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob("*"):
            if old.stat().st_mtime < time.time() - _KEEP_S:
                old.unlink()
        draft = path.with_suffix(f".{os.getpid()}.tmp")
        draft.write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
        os.replace(draft, path)
    except OSError:  # stx-allow: fallback (reason: without a cache the next start only records again)
        pass


def _record(opening: str, params: dict[str, Any]) -> Answers | None:
    """Ask a short-lived real server the same; ``None`` when it fails."""
    child = subprocess.Popen(
        [sys.executable, "-P", "-c", _FULL_SERVER],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    timer = threading.Timer(_RECORD_TIMEOUT_S, child.kill)
    timer.start()
    assert child.stdin is not None and child.stdout is not None

    def send(message: dict[str, Any]) -> None:
        child.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        child.stdin.flush()

    def ask(method: str, **more: Any) -> dict[str, Any]:
        send({"id": method, "method": method, **more})
        for line in child.stdout:
            reply = json.loads(line)
            if reply.get("id") == method:
                return {k: reply[k] for k in ("result", "error") if k in reply}
        raise EOFError(method)

    try:
        answers = {opening: ask(opening, params=params)}
        if opening != "initialize":
            return answers
        send({"method": "notifications/initialized"})
        methods = ["ping"]
        for capability in answers[opening]["result"]["capabilities"]:
            methods += _LISTS.get(capability, ())
        for method in methods:
            answer = ask(method)
            if not answer["result"].get("nextCursor"):
                answers[method] = answer
        return answers
    except (OSError, EOFError, ValueError, KeyError, TypeError):
        return None  # the caller runs the real server, which reports the fault
    finally:
        timer.cancel()
        child.stdout.close()
        try:
            child.stdin.close()
        except OSError:
            pass
        try:
            child.wait(5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def _greeting(opening: str, params: dict[str, Any]) -> Answers | None:
    key = _key(opening, params)
    if key is None:
        return None
    path = _cache_dir() / f"{key}.json"
    answers = _read(path, opening)
    if answers is None:
        answers = _record(opening, params)
        if answers is not None:
            _write(path, answers)
    return answers


class _Replayed(io.RawIOBase):
    """Lines already read, then the rest of the real stdin."""

    def __init__(self, lines: list[bytes], rest: BinaryIO) -> None:
        self._first = b"".join(lines)
        self._rest = rest

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        data = self._first[: len(buffer)]
        self._first = self._first[len(data) :]
        if not data:
            data = self._rest.read1(len(buffer))  # type: ignore[attr-defined]
        buffer[: len(data)] = data
        return len(data)


def _reply_id(line: bytes) -> Any:
    try:
        return json.loads(line).get("id")
    except (ValueError, AttributeError):
        return None


class _WithoutReply(io.RawIOBase):
    """The real stdout, minus the one reply the client already has."""

    def __init__(self, reply_id: Any, out: BinaryIO) -> None:
        self._id = reply_id
        self._out = out
        self._held: bytes | None = b""

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        # ``BufferedWriter`` calls this once per flush and never flushes us, so
        # what passes through leaves at once.
        data = bytes(data)
        if self._held is None:
            self._out.write(data)
            self._out.flush()
            return len(data)
        *lines, self._held = (self._held + data).split(b"\n")
        for number, line in enumerate(lines):
            if _reply_id(line) == self._id:
                self._out.write(b"\n".join([*lines[number + 1 :], self._held]))
                self._held = None
                break
            self._out.write(line + b"\n")
        self._out.flush()
        return len(data)


def serve_stdio(
    run_full: Callable[[], None],
    *,
    greeting: Callable[[str, dict[str, Any]], Answers | None] = _greeting,
) -> None:
    """Serve MCP on stdio; ``run_full`` is the real server on ``sys.stdin/stdout``."""
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    # What the real server must hear again; empty until ``initialize``.
    replay: list[bytes] = []
    answers: Answers = {}
    greeted_id: Any = None
    while line := stdin.readline():
        try:
            message = json.loads(line)
        except ValueError:
            message = None
        method = message.get("method") if isinstance(message, dict) else None
        params = (message.get("params") or {}) if method else {}
        if not isinstance(params, dict):
            method, params = None, {}  # not MCP: the real server says so
        if method == "notifications/initialized" and replay:
            replay.append(line)
            continue
        if method and "id" not in message and replay:
            continue  # it speaks of requests that have all been answered
        if method in _OPENINGS and not replay:
            answers = greeting(method, params) or {}
        elif set(params) - {"_meta"}:
            answers = {}
        if method not in answers or "id" not in message:
            return _hand_over(run_full, [*replay, line], stdin, stdout, greeted_id)
        if method == "initialize":
            replay.append(line)
            greeted_id = message["id"]
        reply = {"jsonrpc": "2.0", "id": message["id"], **answers[method]}
        text = json.dumps(reply, ensure_ascii=False, separators=(",", ":"))
        stdout.write(text.encode() + b"\n")
        stdout.flush()


def _hand_over(
    run_full: Callable[[], None],
    lines: list[bytes],
    stdin: BinaryIO,
    stdout: BinaryIO,
    greeted_id: Any,
) -> None:
    """Run the real server on ``lines`` and all that follows them."""
    saved = sys.stdin, sys.stdout
    sys.stdin = io.TextIOWrapper(
        io.BufferedReader(_Replayed(lines, stdin)), encoding="utf-8"
    )
    if greeted_id is not None:
        sys.stdout = io.TextIOWrapper(
            io.BufferedWriter(_WithoutReply(greeted_id, stdout)), encoding="utf-8"
        )
    try:
        run_full()
    finally:
        sys.stdin, sys.stdout = saved
