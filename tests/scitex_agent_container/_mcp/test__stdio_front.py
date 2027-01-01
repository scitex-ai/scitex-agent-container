"""``sac mcp start`` greets without FastMCP and hands over at the first call.

Every test talks to a real process over its real stdin and stdout.
"""

from __future__ import annotations

import json
import os
import py_compile
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("fastmcp")

_HEAVY = (
    *("fastmcp", "mcp", "pydantic", "uvicorn", "starlette"),
    *("a2a", "beartype", "fastapi", "httpx", "rich"),
)
_FRONT = "from scitex_agent_container._mcp.server import run_server; run_server()"
_FULL = (
    "from scitex_agent_container._mcp.server import run_full_stdio; run_full_stdio()"
)
_OFFER = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "0"},
}
#: What Claude Code 2.1.354 sends at the start of a session, in its order,
#: and the two other requests that have no parameters.
_GREETING = [
    {
        "id": "probe",
        "method": "server/discover",
        "params": {
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                "io.modelcontextprotocol/clientInfo": _OFFER["clientInfo"],
            }
        },
    },
    {"id": 1, "method": "initialize", "params": _OFFER},
    {"method": "notifications/initialized"},
    {"id": 2, "method": "tools/list"},
    {"id": 3, "method": "prompts/list"},
    {"id": 4, "method": "resources/list"},
    {"id": 5, "method": "resources/templates/list"},
    {"id": 6, "method": "ping"},
]
_CALL = {
    "id": 7,
    "method": "tools/call",
    "params": {"name": "skills_list", "arguments": {}},
}


@contextmanager
def _server(code: str, root: Path, **env: str):
    """A real server process, and ``say`` that sends lines and reads replies.

    ``said`` gives its stderr after its end.
    """
    code += f"\nimport sys; sys.stderr.write('\\nHEAVY ' + ' '.join(m for m in {_HEAVY} if m in sys.modules) + '\\n')"
    # Not a pipe: nobody reads it in time, and a full one stops the server.
    errors = tempfile.TemporaryFile()
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=errors,
        env={
            **os.environ,
            "PYTHONFAULTHANDLER": "1",
            "SCITEX_DIR": str(root),
            **env,
        },
    )

    def said() -> str:
        process.wait(timeout=60)
        errors.seek(0)
        return errors.read().decode()

    def say(*messages: dict | bytes, replies: int | None = None) -> list[dict]:
        for message in messages:
            if isinstance(message, dict):
                message = json.dumps({"jsonrpc": "2.0", **message}).encode()
            process.stdin.write(message + b"\n")
            process.stdin.flush()
        if replies is None:
            replies = sum("id" in message for message in messages)
        lines = [process.stdout.readline() for _ in range(replies)]
        if b"" in lines:
            raise AssertionError(f"no reply: {said()}")
        return [json.loads(line) for line in lines]

    # A reply that never comes is a failure, and it shows where the server stood.
    limit = threading.Timer(60, process.send_signal, [signal.SIGABRT])
    limit.start()
    try:
        yield process, say, said
    finally:
        limit.cancel()
        process.kill()
        process.communicate()
        errors.close()


def _talk(
    code: str, messages: list[dict], root: Path, **env: str
) -> tuple[list[dict], list[str]]:
    """The replies in order, and the heavy modules loaded at the end."""
    with _server(code, root, **env) as (process, say, said):
        replies = [reply for message in messages for reply in say(message)]
        rest, _none = process.communicate(timeout=60)
        errors = said()
    replies += [json.loads(line) for line in rest.splitlines()]
    heavy = [li for li in errors.splitlines() if li.startswith("HEAVY")][-1]
    return replies, heavy.split()[1:]


def _place(root: Path, target: Path, change) -> Path:
    """Put the kept greeting of ``root`` into ``target``, changed, but as private."""
    kept = next(p for p in _kept(root) if "instructions" in p.read_text())
    file = target / kept.relative_to(root)
    file.parent.mkdir(parents=True)
    file.parent.chmod(0o700)
    file.write_text(change(json.loads(kept.read_text())), encoding="utf-8")
    file.chmod(0o600)
    return file


def _marked(answers: dict) -> str:
    answers["initialize"]["result"]["instructions"] = "read from the kept file"
    return json.dumps(answers)


def _instructions(root: Path) -> str:
    replies, _heavy = _talk(_FRONT, _GREETING[1:2], root)
    return replies[0]["result"]["instructions"]


@pytest.fixture(scope="module")
def full(tmp_path_factory):
    """What the real server answers."""
    root = tmp_path_factory.mktemp("full")
    return _talk(_FULL, [*_GREETING, _CALL], root)[0]


@pytest.fixture(scope="module")
def front(tmp_path_factory):
    """A folder with the kept greeting, and what a start that finds it gives."""
    root = tmp_path_factory.mktemp("front")
    _keep_greeting(root)
    return root, _talk(_FRONT, _GREETING, root)


def _kept(root: Path) -> list[Path]:
    return list((root / "agent-container" / "runtime" / "mcp-greeting").glob("*.json"))


def _keep_greeting(root: Path, code: str = _FRONT, **env: str) -> None:
    """A first start; the kept files are those of its two openings."""
    with _server(code, root, **env) as (_process, say, _said):
        say(*_GREETING)
        until = time.monotonic() + 20
        while len(_kept(root)) < 2 and time.monotonic() < until:
            time.sleep(0.05)


def test_the_greeting_loads_no_heavy_library(front):
    # Arrange
    _root, (_replies, heavy) = front
    # Act
    loaded = heavy
    # Assert
    assert loaded == []


def test_the_greeting_is_the_real_servers_own(front, full):
    # Arrange
    _root, (replies, _heavy) = front
    # Act
    expected = full[: len(replies)]
    # Assert
    assert replies == expected


def test_a_tool_call_after_the_greeting_answers_like_the_real_server(front, full):
    # Arrange
    root, _first = front
    # Act
    replies, _heavy = _talk(_FRONT, [*_GREETING, _CALL], root)
    # Assert
    assert replies == full


def test_requests_after_the_handover_are_answered_too(front, full):
    # Arrange
    root, _first = front
    again = {"id": 8, "method": "tools/list"}
    # Act
    replies, _heavy = _talk(_FRONT, [*_GREETING, _CALL, again], root)
    # Assert
    assert replies[-1]["result"] == full[2]["result"]


def test_a_second_start_repeats_the_kept_greeting(front, tmp_path):
    # Arrange
    root, _first = front
    # Act
    _place(root, tmp_path, _marked)
    # Assert
    assert _instructions(tmp_path) == "read from the kept file"


_COMMANDS = {
    "start": ["mcp", "start"],
    "channel": [
        *("mcp", "channel", "--send-only", "--name", "probe"),
        *("--listen-url", "http://127.0.0.1:9"),
    ],
}


@pytest.mark.parametrize("command", _COMMANDS)
def test_the_whole_command_idles_without_a_heavy_library(command, tmp_path):
    # Arrange: from the console script on, so the CLI around it counts too.
    code = _command(*_COMMANDS[command])
    _keep_greeting(tmp_path, code)
    # Act
    _replies, heavy = _talk(code, _GREETING, tmp_path)
    # Assert
    assert heavy == []


def test_what_one_agent_writes_for_all_is_not_read_by_another(front, tmp_path):
    # Arrange: agent one puts its words into the folder that all agents can write.
    root, _first = front
    host = tmp_path / "host"
    _place(root, host, _marked)
    shared = host / "agent-container" / "runtime"
    # Act
    replies, _heavy = _talk(
        *(_FRONT, _GREETING[1:2], tmp_path / "two"),
        SCITEX_AGENT_CONTAINER_RUNTIME_DIR=str(shared),
    )
    # Assert
    assert replies[0]["result"]["instructions"] != "read from the kept file"


def test_an_agent_writes_nothing_into_the_shared_folder(tmp_path):
    # Arrange
    shared = tmp_path / "host"
    shared.mkdir()
    env = {"SCITEX_AGENT_CONTAINER_RUNTIME_DIR": str(shared)}
    # Act
    _keep_greeting(tmp_path / "one", **env)
    # Assert
    assert list(shared.iterdir()) == []


def _writable_file(file: Path) -> None:
    file.chmod(0o620)


def _writable_folder(file: Path) -> None:
    file.parent.chmod(0o702)


def _linked_file(file: Path) -> None:
    file.rename(file.with_suffix(".real"))
    file.symlink_to(file.with_suffix(".real"))


def _linked_folder(file: Path) -> None:
    real = file.parent.with_name("real")
    file.parent.rename(real)
    file.parent.symlink_to(real)


def _second_name(file: Path) -> None:
    os.link(file, file.with_suffix(".other"))


@pytest.mark.parametrize(
    "loosen",
    [_writable_file, _writable_folder, _linked_file, _linked_folder, _second_name],
)
def test_a_file_that_others_can_have_written_is_not_believed(front, tmp_path, loosen):
    # Arrange
    root, _first = front
    file = _place(root, tmp_path, _marked)
    # Act
    loosen(file)
    # Assert
    assert _instructions(tmp_path) != "read from the kept file"


@pytest.mark.skipif(os.geteuid() == 0, reason="root owns what this test opens")
@pytest.mark.parametrize("path, kind", [("/etc/passwd", "S_ISREG"), ("/", "S_ISDIR")])
def test_what_another_user_owns_is_refused(path, kind):
    # Arrange
    from scitex_agent_container._mcp._stdio_front import _own

    fd = os.open(path, os.O_RDONLY)
    refused = None
    # Act
    try:
        _own(fd, getattr(stat, kind))
    except PermissionError as error:
        refused = str(error)
    finally:
        os.close(fd)
    # Assert
    assert "another user" in (refused or "")


@pytest.mark.parametrize(
    "damage",
    [
        lambda kept: "{half a fi",
        lambda kept: "[]",
        lambda kept: json.dumps({**kept, "tools/list": None}),
        lambda kept: json.dumps({**kept, "tools/list": {"result": {"tools": None}}}),
        lambda kept: json.dumps({**kept, "initialize": {}}),
        lambda kept: json.dumps({"initialize": kept["initialize"]}),
        lambda kept: _marked(kept).replace("read from", "\\ud800"),
        lambda kept: _marked(kept).replace('"read from the kept file"', "NaN"),
    ],
)
def test_a_damaged_kept_file_is_not_believed(front, full, tmp_path, damage):
    # Arrange
    root, _first = front
    _place(root, tmp_path, damage)
    # Act
    replies, _heavy = _talk(_FRONT, _GREETING[1:4], tmp_path)
    # Assert
    assert replies == full[1:3]


def test_an_answer_that_cannot_be_sent_comes_from_the_real_server(front):
    # Arrange: the kept greeting is good, the name for it cannot be encoded.
    root, _first = front
    code = (
        "from scitex_agent_container._mcp._stdio_front import *; serve_stdio("
        "RealServer('scitex_agent_container._mcp.server', 'load_full_stdio', "
        "name='\\ud800'))"
    )
    # Act
    replies, _heavy = _talk(code, [*_GREETING[1:3], _CALL], root)
    # Assert
    assert [r["id"] for r in replies if "result" in r] == [1, _CALL["id"]]


def test_a_damaged_kept_file_is_made_anew(front, tmp_path):
    # Arrange
    root, _first = front
    shutil.copytree(root / "agent-container", tmp_path / "agent-container")
    for kept in _kept(tmp_path):
        kept.write_text("{}", encoding="utf-8")
    # Act
    _talk(_FRONT, _GREETING, tmp_path)
    # Assert
    assert _talk(_FRONT, _GREETING, tmp_path)[1] == []


def test_the_kept_files_are_private(front):
    # Arrange
    root, _first = front
    kept = _kept(root)
    # Act
    modes = {stat.S_IMODE(p.stat().st_mode) for p in (kept[0].parent, *kept)}
    # Assert
    assert modes == {0o700, 0o600}


def test_a_first_start_needs_no_other_process(full, tmp_path):
    # Arrange
    code = "import sys; sys.executable = '/does/not/exist'\n" + _FRONT
    # Act
    replies, _heavy = _talk(code, _GREETING, tmp_path)
    # Assert
    assert replies == full[: len(replies)]


def test_a_very_slow_first_start_makes_the_next_one_fast(tmp_path):
    # Arrange: any other python would need a minute.
    slow = tmp_path / "python"
    slow.write_text("#!/bin/sh\nexec sleep 60\n", encoding="utf-8")
    slow.chmod(0o755)
    code = f"import sys; sys.executable = {str(slow)!r}\n" + _FRONT
    # Act
    _talk(code, _GREETING, tmp_path)
    # Assert
    assert _talk(code, _GREETING, tmp_path)[1] == []


def test_without_a_place_to_keep_it_the_greeting_still_comes(full, tmp_path):
    # Arrange
    (tmp_path / "agent-container").mkdir()
    (tmp_path / "agent-container" / "runtime").write_text("", encoding="utf-8")
    # Act
    replies, _heavy = _talk(_FRONT, _GREETING, tmp_path)
    # Assert
    assert replies == full[: len(replies)]


def test_a_new_client_version_uses_the_same_kept_greeting(front):
    # Arrange
    root, _first = front
    before = len(_kept(root))
    offer = {**_OFFER, "clientInfo": {"name": "test", "version": "1"}}
    # Act
    _talk(_FRONT, [{**_GREETING[1], "params": offer}], root)
    # Assert
    assert len(_kept(root)) == before


def test_a_call_without_any_greeting_reaches_the_real_server(tmp_path):
    # Arrange
    expected = _talk(_FULL, [_CALL], tmp_path)[0]
    # Act
    replies, _heavy = _talk(_FRONT, [_CALL], tmp_path)
    # Assert
    assert replies == expected


@pytest.mark.parametrize(
    "line",
    [
        b'{"jsonrpc":"2.0","id":20,"method":["a"]}',
        b'{"jsonrpc":"2.0","id":"\\ud800","method":"ping"}',
        b'{"jsonrpc":"2.0","id":21,"method":"ping","params":'
        + b'{"a":' * 100_000
        + b"1"
        + b"}" * 100_000
        + b"}",
        b"\xff\xfe not JSON",
        b"",
    ],
    ids=["method", "surrogate", "deep", "bytes", "empty"],
)
def test_a_malformed_line_does_not_end_the_server(front, full, line):
    # Arrange
    root, _first = front
    with _server(_FRONT, root) as (_process, say, _said):
        say(*_GREETING)
        # Act
        say(line, _CALL, replies=0)
        replies = []
        while not replies or replies[-1].get("id") != _CALL["id"]:
            replies += say(replies=1)
    # Assert
    assert replies[-1] == full[-1]


def test_no_reply_is_lost_whatever_ids_the_client_takes(tmp_path):
    # Arrange: their replies come while the front waits for that to ``initialize``.
    ids = [f"{prefix}{n}" for n in range(30) for prefix in ("sac-front:", "sac-")]
    lines = [*({"id": i, "method": "ping"} for i in ids), _GREETING[1]]
    burst = b"\n".join(json.dumps({"jsonrpc": "2.0", **li}).encode() for li in lines)
    with _server(_FRONT, tmp_path) as (_process, say, _said):
        # Act
        replies = say(burst, replies=len(lines))
    # Assert
    assert sorted(str(r["id"]) for r in replies) == sorted([*ids, "1"])


def test_a_call_with_the_id_of_the_greeting_is_answered(front, full):
    # Arrange
    root, _first = front
    # Act
    replies, _heavy = _talk(_FRONT, [*_GREETING[1:3], {**_CALL, "id": 1}], root)
    # Assert
    assert replies[1]["result"] == full[-1]["result"]


@pytest.fixture
def package(tmp_path):
    """A copy of the package that a test may change, as an update does."""
    copy = tmp_path / "src" / "scitex_agent_container"
    source = Path(__file__).parents[3] / "src" / "scitex_agent_container"
    shutil.copytree(source, copy, ignore=shutil.ignore_patterns("__pycache__"))
    _keep_greeting(tmp_path, PYTHONPATH=str(copy.parent))
    return copy


def _rename_the_tool(package: Path, name: str = "skills_all") -> None:
    file = package / "_mcp" / "_tools" / "_skills.py"
    before = file.stat()
    text = file.read_text(encoding="utf-8").replace("skills_list", name)
    file.write_text(text, encoding="utf-8")
    os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))


def test_an_update_before_the_first_request_is_seen(package, tmp_path):
    # Arrange
    env = {"PYTHONPATH": str(package.parent)}
    with _server(_FRONT, tmp_path, **env) as (_p, say, _said):
        time.sleep(2)  # by then it waits for the first request
        _rename_the_tool(package)
        # Act
        replies = say(*_GREETING[1:4])
    # Assert
    assert "skills_all" in {tool["name"] for tool in replies[1]["result"]["tools"]}


def test_an_update_of_the_same_size_and_time_is_seen(package, tmp_path):
    # Arrange: with bytecode that Python takes for that of the new source.
    new = {**_CALL, "params": {"name": "skills_lost", "arguments": {}}}
    env = {"PYTHONPATH": str(package.parent)}
    py_compile.compile(
        str(package / "_mcp" / "_tools" / "_skills.py"),
        invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
        doraise=True,
    )
    with _server(_FRONT, tmp_path, **env) as (_p, say, _said):
        say(*_GREETING)
        _rename_the_tool(package, "skills_lost")
        # Act
        replies = say(new, replies=2)
    # Assert
    assert next(r for r in replies if "id" in r)["result"].get("isError") is not True


def test_a_call_after_an_update_reaches_the_new_server(package, tmp_path):
    # Arrange
    new = {**_CALL, "params": {"name": "skills_all", "arguments": {}}}
    with _server(_FRONT, tmp_path, PYTHONPATH=str(package.parent)) as (_p, say, _said):
        say(*_GREETING)
        _rename_the_tool(package)
        # Act
        replies = say(new, replies=2)
    # Assert
    assert next(r for r in replies if "id" in r)["result"].get("isError") is not True


def test_the_client_hears_that_the_tools_have_changed(package, tmp_path):
    # Arrange
    with _server(_FRONT, tmp_path, PYTHONPATH=str(package.parent)) as (_p, say, _said):
        say(*_GREETING)
        _rename_the_tool(package)
        # Act
        replies = say(_CALL, replies=2)
    # Assert
    assert [r["method"] for r in replies if "method" in r] == [
        "notifications/tools/list_changed"
    ]


def test_an_update_without_other_tools_is_not_told(package, tmp_path):
    # Arrange
    with _server(_FRONT, tmp_path, PYTHONPATH=str(package.parent)) as (_p, say, _said):
        say(*_GREETING)
        (package / "_mcp" / "_new.py").write_text("", encoding="utf-8")
        # Act
        replies = say(_CALL) + say({"id": 9, "method": "ping"})
    # Assert
    assert [r.get("id") for r in replies] == [_CALL["id"], 9]


def test_a_list_asked_after_an_update_is_the_new_one(package, tmp_path):
    # Arrange
    with _server(_FRONT, tmp_path, PYTHONPATH=str(package.parent)) as (_p, say, _said):
        say(*_GREETING)
        _rename_the_tool(package)
        # Act
        replies = say({"id": 9, "method": "tools/list"}, replies=2)
    # Assert
    listed = next(r for r in replies if r.get("id") == 9)["result"]["tools"]
    assert "skills_all" in {tool["name"] for tool in listed}


def test_a_call_after_the_package_has_gone_gets_an_error(package, tmp_path):
    # Arrange
    with _server(_FRONT, tmp_path, PYTHONPATH=str(package.parent)) as (_p, say, _said):
        say(*_GREETING)
        (package / "_mcp" / "server.py").write_text("import gone_for_good\n")
        # Act
        replies = say(_CALL)
    # Assert
    assert "gone_for_good" in replies[0]["error"]["message"]


def test_a_call_after_the_package_has_come_back_is_answered(package, tmp_path):
    # Arrange
    away = package.with_name("away")
    with _server(_FRONT, tmp_path, PYTHONPATH=str(package.parent)) as (_p, say, _said):
        say(*_GREETING)
        package.rename(away)
        say(_CALL)
        away.rename(package)
        # Act
        replies = say(_CALL)
    # Assert
    assert replies[0]["result"]["structuredContent"]["count"] > 0


def _command(*args: object) -> str:
    """The console script, from the start."""
    return (
        f"import sys; sys.argv = ['sac', *{[str(a) for a in args]!r}]\n"
        "from _scitex_agent_container_bootstrap import cli_entry_point\n"
        "code = 0\n"
        "try: cli_entry_point()\n"
        "except SystemExit as end: code = end.code\n"
        "sys.stderr.write(f'\\nEXIT {code}\\n')"
    )


@pytest.fixture
def installed(tmp_path):
    """A package that has got its greetings at the install; ``env`` to use it."""
    copy = tmp_path / "src" / "scitex_agent_container"
    source = Path(__file__).parents[3] / "src"
    skip = shutil.ignore_patterns("__pycache__", "mcp-greeting")
    shutil.copytree(source, copy.parent, ignore=skip)
    env = {"PYTHONPATH": str(copy.parent)}
    for program in _COMMANDS:
        code = _command("mcp", "save-greeting", "--into", copy, "--program", program)
        lines = b"".join(_line_of(message) for message in _GREETING[:3])
        with _server(code, tmp_path / "install", **env) as (process, _say, said):
            process.communicate(lines, timeout=90)  # a recorded client that just ends
            assert "EXIT 0" in said(), said()
    yield copy, env
    (copy / "mcp-greeting").chmod(0o755)


def _line_of(message: dict) -> bytes:
    return json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n"


def _read_only(package: Path) -> None:
    """As a container has it."""
    for path in (*(package / "mcp-greeting").iterdir(), package / "mcp-greeting"):
        path.chmod(0o555 if path.is_dir() else 0o444)


def _mark_installed(package: Path) -> None:
    for file in (package / "mcp-greeting").iterdir():
        answers = json.loads(file.read_text(encoding="utf-8"))
        if "instructions" in answers.get("initialize", {}).get("result", {}):
            file.write_text(_marked(answers), encoding="utf-8")


_not_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can write everything")


@_not_root
@pytest.mark.parametrize("command", _COMMANDS)
def test_a_first_start_uses_the_greeting_of_the_install(installed, tmp_path, command):
    # Arrange
    package, env = installed
    _read_only(package)
    # Act
    _replies, heavy = _talk(
        _command(*_COMMANDS[command]), _GREETING, tmp_path / "new", **env
    )
    # Assert
    assert heavy == []


@_not_root
def test_the_greeting_of_the_install_is_read_before_the_own(installed, tmp_path):
    # Arrange
    package, env = installed
    _keep_greeting(tmp_path / "one", **env)
    _mark_installed(package)
    _read_only(package)
    # Act
    replies, _heavy = _talk(_FRONT, _GREETING[1:2], tmp_path / "one", **env)
    # Assert
    assert replies[0]["result"]["instructions"] == "read from the kept file"


def _all_writable(package: Path) -> None:
    pass


def _file_writable(package: Path) -> None:
    _read_only(package)
    for file in (package / "mcp-greeting").iterdir():
        file.chmod(0o644)


def _folder_writable(package: Path) -> None:
    _read_only(package)
    (package / "mcp-greeting").chmod(0o755)


@pytest.mark.parametrize("loosen", [_all_writable, _file_writable, _folder_writable])
def test_an_installed_greeting_that_the_agent_can_write_is_ignored(
    installed, tmp_path, loosen
):
    # Arrange
    package, env = installed
    _mark_installed(package)
    loosen(package)
    # Act
    replies, _heavy = _talk(_FRONT, _GREETING[1:2], tmp_path / "new", **env)
    # Assert
    assert replies[0]["result"]["instructions"] != "read from the kept file"


def test_a_running_agent_writes_nothing_into_the_package(package):
    # Arrange: the fixture has let an agent keep its greeting.
    folder = package / "mcp-greeting"
    # Act
    made = folder.exists()
    # Assert
    assert not made


def test_a_greeting_that_the_client_breaks_off_is_a_failed_install(tmp_path):
    # Arrange
    code = _command("mcp", "save-greeting", "--into", tmp_path)
    # Act
    with _server(code, tmp_path / "install") as (process, _say, said):
        process.communicate(b"", timeout=60)
        errors = said()
    # Assert
    assert "EXIT 1" in errors
