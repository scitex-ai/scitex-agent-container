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
greeting again, under an id of our own, and then the rest of stdin.

The code on disk may change while this process stands idle, so its contents are
compared before every answer. After a change the server is loaded as it is NOW,
from its source and not from bytecode, and the client hears which lists differ;
if it cannot be loaded, that request gets an error and this process goes on.

Kept answers become words that a model reads, so no agent may write them for
another. They are read from two places only: ``mcp-greeting`` in the installed
package, if this process cannot write there (a container has the package
read-only, and only :func:`save_greeting` at the install writes it), and then
this agent's own ``~/.scitex``, if this user alone can have written it.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.machinery
import io
import json
import os
import secrets
import stat
import sys
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple

import scitex_logging as slogging

__all__ = ["RealServer", "save_greeting", "serve_stdio"]

log = slogging.getLogger(__name__)

Answers = dict[str, dict[str, Any]]  # method -> {"result": ...} or {"error": ...}

#: Raise it when the stored form changes.
_FORM = 3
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
_KEEP_S = 30 * 24 * 3600
_FOLDER = "mcp-greeting"
#: How long :func:`save_greeting` waits for the lists after the client's end.
_PATIENCE_S = 60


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
    """Code and libraries on disk now; ``None`` when a library is missing.

    The code by its contents: size and time stay the same in some updates. The
    libraries by the version that is installed.
    """
    try:
        parts = [_FORM, sys.version, *map(version, _LIBRARIES)]
        settings = sorted(i for i in os.environ.items() if i[0].startswith("FASTMCP_"))
        state = hashlib.sha256(json.dumps([parts, settings]).encode())
        for folder, folders, files in os.walk(Path(__file__).parents[1]):
            folders.sort()
            for name in sorted(files):
                if name.endswith(".py"):
                    path = os.path.join(folder, name)
                    with open(path, "rb", buffering=0) as file:
                        code = file.read()
                    state.update(f"\0{path}\0{len(code)}\0".encode())
                    state.update(code)
    except (PackageNotFoundError, OSError):
        return None
    return state.hexdigest()


def _without_names(given: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in given.items() if k not in _CLIENT_NAMES}


def _installed_folder() -> Path:
    return Path(__file__).parents[1] / _FOLDER


def _own_folder() -> Path:
    """This agent's: never a folder that another agent can write too."""
    root = Path(os.environ.get("SCITEX_DIR") or Path.home() / ".scitex").expanduser()
    return root / "agent-container" / "runtime" / _FOLDER


def _kept_name(server: RealServer, state: str, method: str, params: dict) -> str:
    offer = json.loads(json.dumps(params), object_hook=_without_names)
    parts = [state, server.module, server.load, method, offer]
    key = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:32]
    return f"{key}.json"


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


def _encoded(message: Any) -> bytes:
    """``ValueError`` for what can be read but not be sent: lone surrogates, NaN."""
    text = json.dumps(
        message, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )
    return text.encode()


def _own(
    fd: int, kind: Callable[[int], bool], owner: int | None = None
) -> os.stat_result:
    """Nobody but ``owner`` (this user) can have written what ``fd`` is open on."""
    found = os.fstat(fd)
    if not kind(found.st_mode):
        raise PermissionError("not what it should be")
    if found.st_uid != (os.geteuid() if owner is None else owner):
        raise PermissionError("it belongs to another user")
    if found.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise PermissionError("others may write it")
    return found


#: ``O_NONBLOCK``: a named pipe in the place of a file must not stop us.
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _read(path: Path, opening: str, *, installed: bool = False) -> Answers:
    """The kept answers; empty when there are none or they are not to be believed.

    ``installed``: they came with the package. Then the owner of its code must own
    them, and this process must be unable to write them.
    """
    folder = file = -1
    try:
        owner = os.stat(__file__).st_uid if installed else None
        folder = os.open(path.parent, _READ | os.O_DIRECTORY)
        _own(folder, stat.S_ISDIR, owner)
        file = os.open(path.name, _READ, dir_fd=folder)
        if _own(file, stat.S_ISREG, owner).st_nlink != 1:
            raise PermissionError("it has a second name")
        if installed and any(
            os.access(name, os.W_OK, dir_fd=folder) for name in (".", path.name)
        ):
            raise PermissionError("this process may write it")
        with open(file, "rb", closefd=False) as kept:
            answers = json.loads(kept.read())
        _encoded(answers)
        if not _complete(opening, answers):
            raise ValueError("it is damaged")
        return answers
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("sac mcp: kept greeting %s is not used: %s", path, exc)
        return {}
    finally:
        for fd in (file, folder):
            if fd >= 0:
                os.close(fd)


def _kept_answers(server: RealServer, state: str, method: str, params: dict) -> Answers:
    name = _kept_name(server, state, method, params)
    return _read(_installed_folder() / name, method, installed=True) or _read(
        _own_folder() / name, method
    )


def _write(path: Path, answers: Answers, *, public: bool = False) -> bool:
    """``public``: others may read it, as they may read the package."""
    draft = f"{secrets.token_hex(8)}.tmp"
    folder = -1
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = os.open(path.parent, _READ | os.O_DIRECTORY)
        if os.fstat(folder).st_uid == os.geteuid():
            os.fchmod(folder, 0o755 if public else 0o700)
        _own(folder, stat.S_ISDIR)
        for name in os.listdir(folder):
            with suppress(FileNotFoundError):  # the agent's other program writes too
                old = os.stat(name, dir_fd=folder, follow_symlinks=False)
                if old.st_mtime < time.time() - _KEEP_S:
                    os.unlink(name, dir_fd=folder)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        with open(os.open(draft, flags, 0o600, dir_fd=folder), "w") as file:
            json.dump(answers, file)
            if public:
                os.fchmod(file.fileno(), 0o644)
        os.replace(draft, path.name, src_dir_fd=folder, dst_dir_fd=folder)
        return True
    except OSError as exc:  # stx-allow: fallback (reason: without kept answers the next start is the real server again)
        log.warning("sac mcp: the greeting cannot be kept in %s: %s", path, exc)
        return False
    finally:
        if folder >= 0:
            os.close(folder)


class _Message(NamedTuple):
    method: str
    id: Any  # ``None`` for a notification
    params: dict[str, Any]


def _parse(line: bytes) -> _Message | None:
    """An ordinary request or notification; ``None`` is for the real server."""
    try:
        message = json.loads(line.decode())
        _encoded(message)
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
    return _encoded({"jsonrpc": "2.0", **message}) + b"\n"


def _reply(
    server: RealServer, message: _Message, answer: dict[str, Any]
) -> bytes | None:
    """The line for the client; ``None`` when the real server must answer."""
    try:
        if message.method == "initialize" and server.name:
            answer["result"]["serverInfo"]["name"] = server.name
        return _line(id=message.id, **answer)
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        log.warning("sac mcp: a kept answer cannot be sent: %r", exc)
        return None


class _Between:
    """Stands between the client and the real server, line by line.

    It asks the server things of its own: ``initialize`` once more when the client
    has been greeted, and the lists when ``keep`` gives a file for an opening. The
    ids of these requests are random and stand in ``_own``. Replies to exactly
    these stay here; every other line goes through.
    ``told`` is what the client was told before; it hears which lists differ.
    """

    def __init__(
        self,
        told: Answers,
        keep: Callable[[str, dict[str, Any]], Callable[[Answers], None]] | None,
    ) -> None:
        self._told = told
        self._keep = keep
        self._own: dict[str, str] = {}  # id -> method
        self._client: dict[Any, tuple[str, Callable[[Answers], None]]] = {}
        self._answers: Answers = {}
        self._keep_all: Callable[[Answers], None] | None = None
        self._all_kept = threading.Event()
        #: How long the end of the client is held back until all is kept.
        self.patience: float = 0

    def ask(self, method: str, **more: Any) -> bytes:
        """A request of our own."""
        request_id = f"sac-{secrets.token_hex(16)}"
        self._own[request_id] = method
        return _line(id=request_id, method=method, **more)

    def greet_again(self, params: dict[str, Any]) -> bytes:
        if self._keep:
            self._keep_all = self._keep("initialize", params)
        return self.ask("initialize", params=params)

    def heard(self, line: bytes) -> bytes:
        """A line of the client, on its way to the server."""
        if not line and self.patience:
            self._all_kept.wait(self.patience)
        message = _parse(line) if self._keep else None
        if message is None or message.id in self._own:
            return line
        if message.method in _OPENINGS and message.id is not None:
            keep = self._keep(message.method, message.params)
            self._client[message.id] = (message.method, keep)
        elif message.method == "notifications/initialized" and line.endswith(b"\n"):
            self._keep = None
            line += b"".join(map(self.ask, ("ping", *_LISTS)))
        return line

    def said(self, line: bytes) -> bytes:
        """A line of the server, on its way to the client."""
        if not self._own and not self._client:
            return line
        reply = json.loads(line)
        if "method" in reply:
            return line
        answer = {k: reply[k] for k in ("result", "error") if k in reply}
        method = self._own.pop(reply.get("id"), None)
        if method is None:
            opening, keep = self._client.pop(reply.get("id"), (None, None))
            if opening == "initialize":
                self._keep_all = keep
                self._answers[opening] = answer
            elif opening and _complete(opening, {opening: answer}):
                keep({opening: answer})
            return line
        self._answers[method] = answer
        if self._keep_all and _complete("initialize", self._answers):
            self._keep_all(self._answers)
            self._all_kept.set()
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


def _no_stats(path: Any) -> Any:
    raise OSError("bytecode of the same size and time may be of another source")


class _SourceFinder:
    """Finds this package's modules as the other finders do, without bytecode."""

    @classmethod
    def find_spec(cls, fullname: str, path: Any = None, target: Any = None) -> Any:
        if fullname.partition(".")[0] != _PACKAGE:
            return None
        for finder in sys.meta_path:
            find = None if finder is cls else getattr(finder, "find_spec", None)
            spec = find(fullname, path, target) if find else None
            if spec is not None:
                # The loader may be a subclass (beartype puts in its own). One that
                # has no size and time of the source uses no bytecode.
                if isinstance(spec.loader, importlib.machinery.SourceFileLoader):
                    spec.loader.path_stats = _no_stats
                return spec
        return None


def _load(server: RealServer, *, anew: bool) -> Callable[[], None]:
    if anew:
        if _SourceFinder not in sys.meta_path:
            sys.meta_path.insert(0, _SourceFinder)
        importlib.invalidate_caches()
        for name in list(sys.modules):
            if name.partition(".")[0] == _PACKAGE:
                del sys.modules[name]
    return getattr(importlib.import_module(server.module), server.load)(*server.args)


def _keeper(server: RealServer, state: str, into: Path | None, kept: list) -> Callable:
    """Keeps answers of the server that was loaded when the code was in ``state``."""
    folder = into or _own_folder()

    def keep(opening: str, params: dict[str, Any]) -> Callable[[Answers], None]:
        def write(answers: Answers) -> None:
            if _code_state() == state:  # else it is not known whose answers they are
                path = folder / _kept_name(server, state, opening, params)
                if _write(path, answers, public=into is not None):
                    kept.append(opening)

        return write

    return keep


def save_greeting(server: RealServer, package: Path) -> list[str]:
    """Serve the client on stdio by the real server; keep its answers in ``package``.

    For the install only, never for a running agent. Gives the openings of the
    client whose answers were kept.
    """
    kept: list[str] = []
    serve_stdio(server, into=package / _FOLDER, kept=kept)
    return kept


def serve_stdio(
    server: RealServer, *, into: Path | None = None, kept: list[str] | None = None
) -> None:
    """Serve MCP on stdio. ``into`` and ``kept`` are for :func:`save_greeting`."""
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    loaded = _code_state()  # what the modules of this process are from
    greeted: _Message | None = None  # the client's ``initialize``
    initialized: list[bytes] = []
    answers: Answers = {}
    state: str | None = None  # of the code that gave ``answers``
    failed = False
    while line := stdin.readline():
        message = _parse(line)
        method, request_id, params = message or (None, None, {})
        if greeted and method and request_id is None:
            if method == "notifications/initialized":
                initialized = [line]
            continue  # the others speak of requests that have all been answered
        now = state if greeted and method == "ping" and not params else _code_state()
        if method in _OPENINGS and not greeted:
            state = now
            use = now and into is None
            answers = _kept_answers(server, now, method, params) if use else {}
            answer = answers.get(method)
        else:
            answer = None if set(params) - {"_meta"} else answers.get(method)
        changed = failed or now != state
        reply = None
        if answer and request_id is not None and not (changed and method in _LISTS):
            reply = _reply(server, message, answer)
        if reply:
            if method == "initialize":
                greeted = message
            stdout.write(reply)
            stdout.flush()
            continue
        try:
            run = _load(server, anew=failed or now != loaded)
        except Exception as exc:  # stx-allow: fallback (reason: the greeted client gets the error as the reply to its request; before the greeting it is raised)
            if not greeted:
                raise
            log.error("sac mcp: the server cannot be loaded: %r", exc)
            failed = True  # what is half loaded must not stay for the next try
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
        keep = None
        if now and (changed or not greeted):
            keep = _keeper(server, now, into, [] if kept is None else kept)
        between = _Between(answers, keep)
        between.patience = _PATIENCE_S if into and keep else 0
        lines = [between.greet_again(greeted.params), *initialized] if greeted else []
        return _run(run, [*lines, line], stdin, stdout, between)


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
