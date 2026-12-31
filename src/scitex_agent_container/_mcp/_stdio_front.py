"""Answer the MCP greeting without FastMCP; load FastMCP at the first tool call.

Every running agent keeps one ``sac mcp start`` open, and nearly all of them
only ever greet it (``initialize``, ``tools/list``, ...). FastMCP with its
libraries is about 50 MB of private memory per process, held for that greeting.

The greeting is not written a second time here. A start that finds no kept
answers IS the real server, in this process and at once; it is asked the lists
as well, and what it says is kept on disk for the next start under a key that
changes with the code, the library versions and the client's offer. A start that
finds kept answers repeats them.

Any other request loads the real server into this same process: it gets the
greeting again (its second answer to ``initialize`` is dropped) and then the rest
of stdin. The code on disk may have changed by then. If so, the server is loaded
as it is NOW and the client hears which lists differ; if it cannot be loaded,
that request gets an error and this process goes on.
"""

from __future__ import annotations

import hashlib
import importlib
import io
import json
import os
import sys
import time
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple

import scitex_logging as slogging

__all__ = ["RealServer", "serve_stdio"]

log = slogging.getLogger(__name__)

Answers = dict[str, dict[str, Any]]  # method -> {"result": ...} or {"error": ...}

#: Raise it when the stored form changes.
_FORM = 2
#: What a client may send first. Claude Code asks ``server/discover`` before
#: ``initialize`` and goes on with ``initialize`` when the server refuses it.
_OPENINGS = ("server/discover", "initialize")
#: Who the client is changes often (its version) and changes no answer.
_CLIENT_NAMES = ("clientInfo", "io.modelcontextprotocol/clientInfo")
#: The requests without parameters, and the list that each one answers with.
_LISTS = {
    "tools/list": "tools",
    "prompts/list": "prompts",
    "resources/list": "resources",
    "resources/templates/list": "resourceTemplates",
}
_LIBRARIES = ("scitex-agent-container", "fastmcp", "mcp", "pydantic", "pydantic-core")
_PACKAGE = __name__.partition(".")[0]
_OWN_ID = "sac-front:"
_KEEP_S = 30 * 24 * 3600


class RealServer(NamedTuple):
    """Where the real server is. By name, because its code may be loaded anew.

    ``getattr(module, load)(*args)`` imports everything the server needs and
    returns what runs it on ``sys.stdin`` and ``sys.stdout``. The kept greeting
    is the same for all ``args``, but for the name the server gives itself:
    ``name`` says it when it depends on them.
    """

    module: str
    load: str
    args: tuple[Any, ...] = ()
    name: str | None = None


def _code_state() -> str | None:
    """Code and libraries on disk now; ``None`` when a library is missing."""
    try:
        parts: list[Any] = [_FORM, sys.version, *map(version, _LIBRARIES)]
        for folder, folders, files in os.walk(Path(__file__).parents[1]):
            folders.sort()
            for name in sorted(files):
                if name.endswith(".py"):
                    stat = os.stat(os.path.join(folder, name))
                    parts.append((folder, name, stat.st_size, stat.st_mtime_ns))
    except (PackageNotFoundError, OSError):
        return None
    parts.append(sorted(i for i in os.environ.items() if i[0].startswith("FASTMCP_")))
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _without_names(given: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in given.items() if k not in _CLIENT_NAMES}


def _kept_file(server: RealServer, state: str, method: str, params: dict) -> Path:
    offer = json.loads(json.dumps(params), object_hook=_without_names)
    parts = [state, server.module, server.load, method, offer]
    key = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:32]
    root = Path(os.environ.get("SCITEX_DIR") or Path.home() / ".scitex").expanduser()
    return root / "agent-container" / "runtime" / "mcp-greeting" / f"{key}.json"


def _well_formed(method: str, answer: Any) -> bool:
    if not isinstance(answer, dict) or len(answer) != 1:
        return False
    error, result = answer.get("error"), answer.get("result")
    if method != "initialize" and isinstance(error, dict):
        return isinstance(error.get("code"), int) and isinstance(
            error.get("message"), str
        )
    if not isinstance(result, dict):
        return False
    if method == "initialize":
        return isinstance(result.get("protocolVersion"), str) and all(
            isinstance(result.get(k), dict) for k in ("capabilities", "serverInfo")
        )
    if method in _LISTS:
        rows = result.get(_LISTS[method])
        return (
            not result.get("nextCursor")
            and isinstance(rows, list)
            and all(
                isinstance(r, dict) and isinstance(r.get("name"), str) for r in rows
            )
        )
    return True


def _complete(opening: str, answers: Any) -> bool:
    expected = {opening} | ({"ping", *_LISTS} if opening == "initialize" else set())
    return (
        isinstance(answers, dict)
        and set(answers) == expected
        and all(_well_formed(method, answer) for method, answer in answers.items())
    )


def _read(path: Path, opening: str) -> Answers:
    """The kept answers; empty when there are none or they are damaged."""
    try:
        answers = json.loads(path.read_text(encoding="utf-8"))
        if _complete(opening, answers):
            return answers
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        pass
    log.warning("sac mcp: kept greeting %s is damaged; it is made anew", path)
    return {}


def _write(path: Path, answers: Answers) -> None:
    draft = path.with_suffix(f".{os.getpid()}.tmp")
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.chmod(0o700)
        for old in path.parent.iterdir():
            if old.stat().st_mtime < time.time() - _KEEP_S:
                old.unlink()
        with open(
            os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w"
        ) as f:
            json.dump(answers, f)
        os.replace(draft, path)
    except OSError as exc:  # stx-allow: fallback (reason: without kept answers the next start is the real server again)
        log.warning("sac mcp: the greeting cannot be kept in %s: %s", path, exc)


class _Message(NamedTuple):
    method: str
    id: Any  # ``None`` for a notification
    params: dict[str, Any]


def _parse(line: bytes) -> _Message | None:
    """An ordinary request or notification; ``None`` is for the real server."""
    try:
        message = json.loads(line.decode())
        # A lone surrogate can be read and not be written.
        json.dumps(message, ensure_ascii=False).encode()
    except (ValueError, RecursionError):
        return None
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return None
    method, params = message.get("method"), message.get("params", {})
    known_id = type(message.get("id")) in (int, str) or "id" not in message
    if not isinstance(method, str) or not isinstance(params, dict) or not known_id:
        return None
    return _Message(method, message.get("id"), params)


def _line(**message: Any) -> bytes:
    text = json.dumps(
        {"jsonrpc": "2.0", **message}, ensure_ascii=False, separators=(",", ":")
    )
    return text.encode() + b"\n"


class _Between:
    """Stands between the client and the real server, line by line.

    It drops the reply to ``initialize`` that the client already has and, when
    ``keep`` gives a file for an opening, asks the lists and keeps the answers.
    ``told`` is what the client was told before; it hears which lists differ.
    """

    def __init__(
        self,
        greeted_id: Any,
        told: Answers,
        keep: Callable[[str, dict[str, Any]], Path] | None,
    ) -> None:
        self._drop = greeted_id
        self._told = told
        self._keep = keep
        self._open: dict[Any, tuple[str, Path | None]] = {}
        self._answers: Answers = {}
        self._file: Path | None = None

    def heard(self, line: bytes) -> bytes:
        """A line of the client, on its way to the server."""
        message = _parse(line) if self._keep else None
        if message is None:
            return line
        if message.method in _OPENINGS and message.id is not None:
            file = self._keep(message.method, message.params)
            self._open[message.id] = (message.method, file)
        elif message.method == "notifications/initialized" and line.endswith(b"\n"):
            self._keep = None
            for method in ("ping", *_LISTS):
                self._open[_OWN_ID + method] = (method, None)
                line += _line(id=_OWN_ID + method, method=method)
        return line

    def said(self, line: bytes) -> bytes:
        """A line of the server, on its way to the client."""
        if self._drop is None and not self._open:
            return line
        reply = json.loads(line)
        if "method" in reply or reply.get("id") is None:
            return line
        method, file = self._open.pop(reply["id"], (None, None))
        if method:
            answer = {k: reply[k] for k in ("result", "error") if k in reply}
            if file and method != "initialize":
                if _complete(method, {method: answer}):
                    _write(file, {method: answer})
            else:
                self._file = file or self._file
                self._answers[method] = answer
                if self._file and _complete("initialize", self._answers):
                    _write(self._file, self._answers)
        if reply["id"] == self._drop:
            self._drop = None
            return b""
        if not str(reply["id"]).startswith(_OWN_ID):
            return line
        if method in _LISTS and self._told.get(method, answer) != answer:
            kind = method.partition("/")[0]
            return _line(method=f"notifications/{kind}/list_changed")
        return b""


class _FromClient(io.RawIOBase):
    """Lines already read, then the rest of the real stdin."""

    def __init__(self, lines: list[bytes], rest: BinaryIO, between: _Between) -> None:
        self._lines = lines
        self._rest = rest
        self._between = between
        self._data = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        if not self._data:
            line = self._lines.pop(0) if self._lines else self._rest.readline()
            self._data = self._between.heard(line)
        data = self._data[: len(buffer)]
        self._data = self._data[len(data) :]
        buffer[: len(data)] = data
        return len(data)


class _ToClient(io.RawIOBase):
    """The real stdout, one whole line at a time."""

    def __init__(self, out: BinaryIO, between: _Between) -> None:
        self._out = out
        self._between = between
        self._held = b""

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        # ``BufferedWriter`` calls this once per flush and never flushes us, so
        # what passes through leaves at once.
        *lines, self._held = (self._held + bytes(data)).split(b"\n")
        for line in lines:
            self._out.write(self._between.said(line + b"\n"))
        self._out.flush()
        return len(data)


def _load(server: RealServer, *, anew: bool) -> Callable[[], None]:
    if anew:
        importlib.invalidate_caches()
        for name in list(sys.modules):
            if name.partition(".")[0] == _PACKAGE:
                del sys.modules[name]
    return getattr(importlib.import_module(server.module), server.load)(*server.args)


def serve_stdio(server: RealServer) -> None:
    """Serve MCP on stdio."""
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    state = _code_state()
    # What the real server must hear again; empty until ``initialize``.
    replay: list[bytes] = []
    answers: Answers = {}
    greeted_id: Any = None
    anew = False
    while line := stdin.readline():
        message = _parse(line)
        method, request_id, params = message or (None, None, {})
        if replay and method and request_id is None:
            if method == "notifications/initialized":
                replay.append(line)
            continue  # the others speak of requests that have all been answered
        if method in _OPENINGS and not replay:
            file = _kept_file(server, state, method, params) if state else None
            answers = _read(file, method) if file else {}
            answer = answers.get(method)
        else:
            answer = None if set(params) - {"_meta"} else answers.get(method)
            anew = anew or (bool(replay) and _code_state() != state)
        if answer and request_id is not None and not (anew and method in _LISTS):
            if method == "initialize":
                replay.append(line)
                greeted_id = request_id
                if server.name:
                    answer["result"]["serverInfo"]["name"] = server.name
            stdout.write(_line(id=request_id, **answer))
            stdout.flush()
            continue
        try:
            run = _load(server, anew=anew)
        except Exception as exc:  # stx-allow: fallback (reason: the greeted client gets the error as the reply to its request; before the greeting it is raised)
            if not replay:
                raise
            log.error("sac mcp: the server cannot be loaded: %r", exc)
            anew = True  # what is half loaded must not stay for the next try
            if request_id is not None:
                text = (
                    f"the sac server on disk cannot be loaded ({exc!a}); its files may "
                    "have changed or moved since this session started. Try again, "
                    "or restart the session."
                )
                error = {"code": -32603, "message": text}
                stdout.write(_line(id=request_id, error=error))
                stdout.flush()
            continue
        fresh = _code_state() if anew else state
        keep = None
        if fresh and (anew or not replay):

            def keep(opening: str, given: dict[str, Any]) -> Path:
                return _kept_file(server, fresh, opening, given)

        between = _Between(greeted_id, answers, keep)
        return _run(run, [*replay, line], stdin, stdout, between)


def _run(
    run: Callable[[], None],
    lines: list[bytes],
    stdin: BinaryIO,
    stdout: BinaryIO,
    between: _Between,
) -> None:
    """Run the real server on ``lines`` and all that follows them."""
    saved = sys.stdin, sys.stdout
    sys.stdin = io.TextIOWrapper(
        io.BufferedReader(_FromClient(lines, stdin, between)), encoding="utf-8"
    )
    sys.stdout = io.TextIOWrapper(
        io.BufferedWriter(_ToClient(stdout, between)), encoding="utf-8"
    )
    try:
        run()
    finally:
        sys.stdin, sys.stdout = saved
