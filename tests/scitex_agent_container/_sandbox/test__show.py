"""Every way to start or show a ``run.in_memory`` agent refuses before it writes.

Each entry meets each definition that may not run. Afterwards every folder,
file and link of the workspace, the state and the runtime folder must be what
it was. The token file named in the definition does not exist: an entry that
reads the sign-in before it refuses fails with another message.

A definition that may run is shown by each dry entry, and that too leaves every
file as it was, in a home that an earlier start prepared.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from scitex_agent_container._lifecycle._engine_select import check_engine_before_stop
from scitex_agent_container._lifecycle._start import agent_start
from scitex_agent_container._runners import _session_state  # noqa: F401 (see place)
from scitex_agent_container._sandbox import _memory, in_memory_argv
from scitex_agent_container._sandbox._agent_run import (
    AgentTask,
    admit_start,
    run_agent_task,
)
from scitex_agent_container.cli_pkg._explain import render_plan, render_plan_summary
from scitex_agent_container.cli_pkg.sandbox_group import sandbox_exec_agent
from scitex_agent_container.config import load_config
from scitex_agent_container.runtimes._apptainer_runtime import ApptainerContainerRuntime
from scitex_agent_container.runtimes._tui_session_support import state_dir_for_config
from scitex_agent_container.runtimes.claude_session import ClaudeSessionRuntime
from scitex_agent_container.runtimes.hermes_tui import HermesTuiSessionRuntime
from scitex_agent_container.runtimes.openai_session import OpenAISessionRuntime
from scitex_agent_container.runtimes.opencode_tui import OpencodeTuiSessionRuntime
from scitex_agent_container.runtimes.tui_session import TuiSessionRuntime
from tests.scitex_agent_container._helpers.explicit_spec import deep_merge, explicit_doc

VALUE = "invented-sign-in-4711"


def _login(**login) -> dict:
    """Another login in the place of the token file; both together never load."""
    return {"claude": {"token_file": "", **login}}


#: A definition that may not run in memory -> what the refusal names.
DEFINITIONS = {
    "mcp": (
        {"mcp_servers": {"a": {"command": "a"}}, "apptainer": {"env": {"A": VALUE}}},
        "mcp_servers is set",
    ),
    "home files": ({"to_home_layers": ["per-agent"]}, "to_home_layers is not"),
    "no token file": ({"claude": {"token_file": ""}}, "token_file is not set"),
    "account": (_login(account="a"), "account is set"),
    "login file": (_login(credentials_file="/x/c"), "credentials_file is set"),
    "login files": (
        _login(credentials_files=["/x/c"]),
        "credentials_files is set",
    ),
    "provider": (
        _login(provider={"base_url": "http://x.invalid", "auth_token_env": "A_KEY"}),
        "provider is set",
    ),
    "hermes": ({"harness": "hermes"}, "harness hermes"),
    "codex": ({"harness": "codex"}, "harness codex"),
    "headless": ({"runtime": "headless"}, "needs a tmux-supervised TUI runtime"),
}
#: Where a run that really starts may not lie.
PLACES = {
    "disk": ("ext4", "rw", "not in memory"),
    "swap": ("tmpfs", "rw", "without noswap"),
}


def _task(config, path: Path) -> AgentTask:
    (path.parent / "input").mkdir(exist_ok=True)
    return AgentTask(
        config=config,
        input_dir=path.parent / "input",
        prompt="Do it.",
        expect=("a.md",),
        out=path.parent / "out",
        timeout_s=5.0,
    )


def _exec_agent(config, path: Path) -> None:
    """The command itself; its refusal is a printed line and status 96."""
    del config
    out = str(path.parent / "out")
    args = [str(path), "--input", str(path.parent / "input"), "--expect", "a.md"]
    args += ["--prompt-file", str(path.parent / "task.txt"), "--out", out]
    done = CliRunner().invoke(sandbox_exec_agent, [*args, "--timeout", "5"])
    assert done.exit_code == 96, done.output
    raise ValueError(done.output)


#: Entries that really start: they also refuse the wrong place.
STARTS = {
    "sac agents start": lambda c, p: agent_start(str(p)),
    "TUI start": lambda c, p: TuiSessionRuntime().start(c),
    "Hermes TUI start": lambda c, p: HermesTuiSessionRuntime().start(c),
    "OpenCode TUI start": lambda c, p: OpencodeTuiSessionRuntime().start(c),
    "headless start": lambda c, p: ClaudeSessionRuntime().start(c),
    "headless OpenAI start": lambda c, p: OpenAISessionRuntime().start(c),
    "container start": lambda c, p: ApptainerContainerRuntime().start(c),
    "one task": lambda c, p: run_agent_task(_task(c, p)),
}
#: Entries that show the agent, or that come before one that starts it.
SHOWS = {
    "sac agents start --dry-run": lambda c, p: agent_start(str(p), dry_run=True),
    "TUI dry run": lambda c, p: TuiSessionRuntime().start(c, dry_run=True),
    "Hermes TUI dry run": lambda c, p: HermesTuiSessionRuntime().start(c, dry_run=True),
    "OpenCode TUI dry run": (
        lambda c, p: OpencodeTuiSessionRuntime().start(c, dry_run=True)
    ),
    "headless dry run": lambda c, p: ClaudeSessionRuntime().start(c, dry_run=True),
    "headless OpenAI dry run": (
        lambda c, p: OpenAISessionRuntime().start(c, dry_run=True)
    ),
    "container dry run": (
        lambda c, p: ApptainerContainerRuntime().start(c, dry_run=True)
    ),
    "explain": lambda c, p: render_plan(c, spec_path=p),
    "explain, short": lambda c, p: render_plan_summary(c, spec_path=p),
    "sac sandbox exec-agent": _exec_agent,
    "admission of one task": lambda c, p: admit_start(c, str(p)),
    "before a restart stops it": lambda c, p: check_engine_before_stop(str(p)),
}


@pytest.fixture
def place(tmp_path, env_save_restore):
    """An own HOME, runtime folder and work folder, and a run root in memory.

    ``_session_state`` is imported above, because it keeps the runtime folder it
    finds on import.
    """
    shm = Path(tempfile.mkdtemp(prefix="sac-unit-", dir="/dev/shm"))
    env_save_restore.set("HOME", str(tmp_path / "home"))
    env_save_restore.set("SCITEX_AGENT_CONTAINER_RUNTIME_DIR", str(tmp_path / "rt"))
    for name in ("home", "rt", "work", "agents/sealed/input"):
        (tmp_path / name).mkdir(parents=True)
    kernel, _memory.MOUNTINFO = _memory.MOUNTINFO, tmp_path / "mountinfo"
    _memory.MOUNTINFO.write_text("")
    yield tmp_path, shm
    _memory.MOUNTINFO = kernel
    shutil.rmtree(shm, ignore_errors=True)


def _definition(place, changes: dict) -> Path:
    top, shm = place
    spec = {
        "host": "${HOSTNAME}",
        "runtime": "tui",
        "harness": "anthropic",
        "workdir": str(top / "work"),
        "to_home_layers": [],
        "mcp_servers": {},
        "claude": {"token_file": str(top / "no-such-token")},
        "apptainer": {"image": str(top / "ready.sif")},
        "sandbox": {
            "tools": ["Read"],
            "egress": {"allow": ["api.anthropic.com:443"]},
            "env": {"allow": [], "model_key": "CLAUDE_CODE_OAUTH_TOKEN"},
            "run": {
                "root": str(shm / "runs"),
                "in_memory": True,
                "size": "1M",
                "after": "remove",
            },
        },
    }
    (top / "ready.sif").write_bytes(b"\0")
    path = top / "agents" / "sealed" / "spec.yaml"
    path.write_text(yaml.safe_dump(explicit_doc(deep_merge(spec, changes))))
    return path


def _everything(*roots: Path) -> dict[str, tuple]:
    """Each folder, file and link below ``roots``, with what a change would alter."""
    seen = {}
    for root in roots:
        for path in [root, *root.rglob("*")]:
            at = path.lstat()
            seen[str(path)] = (at.st_ino, at.st_mode, at.st_size, at.st_mtime_ns)
    return seen


def _refused(entry, config, path: Path, place, word: str) -> tuple[dict, dict]:
    """Run ``entry``; what was there before and after its refusal."""
    roots = (*place, state_dir_for_config(config).parent)
    (path.parent / "task.txt").write_text("Do it.")
    before = _everything(*(r for r in roots if r.exists()))
    with pytest.raises((ValueError, RuntimeError), match=word):
        entry(config, path)
    return before, _everything(*(r for r in roots if r.exists()))


@pytest.mark.parametrize("case", DEFINITIONS)
@pytest.mark.parametrize("name", [*STARTS, *SHOWS])
def test_a_refused_definition_leaves_every_folder_as_it_was(place, name, case):
    # Arrange
    changes, word = DEFINITIONS[case]
    path = _definition(place, changes)
    config = load_config(str(path))
    # Act
    before, after = _refused({**STARTS, **SHOWS}[name], config, path, place, word)
    # Assert
    assert after == before


@pytest.mark.parametrize("case", PLACES)
@pytest.mark.parametrize("name", STARTS)
def test_a_refused_place_leaves_every_folder_as_it_was(place, name, case):
    # Arrange
    kind, options, word = PLACES[case]
    path = _definition(place, {})
    config = load_config(str(path))
    fd = os.open(place[1], os.O_RDONLY)
    number = _memory.mount_id(fd)
    os.close(fd)
    _memory.MOUNTINFO.write_text(f"{number} 1 0:7 / /x rw - {kind} {kind} {options}\n")
    # Act
    before, after = _refused(STARTS[name], config, path, place, word)
    # Assert
    assert after == before


def _checkout(work: Path) -> None:
    """A clean repository whose index is out of date: ``git status`` renews it."""
    git = ["git", "-C", str(work), "-c", "user.name=t", "-c", "user.email=t@e.invalid"]
    subprocess.run([*git, "init", "-q", "-b", "develop"], check=True)
    (work / "a.md").write_text("a\n")
    subprocess.run([*git, "add", "a.md"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "start"], check=True)
    os.utime(work / "a.md", (1, 1))


def _command(*args: str) -> None:
    """``sac`` as a program of its own, so that its log files count too."""
    done = subprocess.run(
        [sys.executable, "-m", "scitex_agent_container", *args],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    sys.stderr.write(done.stdout + done.stderr)


#: Entries that only show: each gives the text it shows, or prints it.
DRY = {
    **{name: SHOWS[name] for name in SHOWS if "dry" in name or "explain" in name},
    "the command, --dry-run": (
        lambda c, p: _command("agents", "start", str(p), "--dry-run")
    ),
    "the command, explain": lambda c, p: _command("agents", "explain", "sealed"),
}


@pytest.fixture
def prepared(place, env_save_restore):
    """A definition that may run, and the home an earlier start left behind."""
    top, _shm = place
    _checkout(top / "work")
    path = _definition(
        place, {"apptainer": {"env": {"A_TOKEN": VALUE, "A_PLAIN": "shown"}}}
    )
    token = top / "no-such-token"  # now there is one
    token.write_text(VALUE)
    token.chmod(0o600)
    agents = top / "home" / ".scitex" / "agent-container" / "agents"
    agents.mkdir(parents=True)
    (agents / "sealed").symlink_to(path.parent)
    config = load_config(str(path))
    files = {
        ".mcp.json": f'{{"mcpServers": {{"a": {{"env": {{"A_KEY": "{VALUE}"}}}}}}}}',
        ".env": f"A_KEY={VALUE}\n",
        ".claude/.credentials.json": f'{{"token": "{VALUE}"}}',
        ".claude/settings.json": "{}",
        ".claude.json": "{}",
        ".hermes/auth.json": f'{{"token": "{VALUE}"}}',
        ".hermes/.env": f"A_KEY={VALUE}\n",
        ".codex/auth.json": f'{{"token": "{VALUE}"}}',
    }
    # The program looks in its own runtime folder, the rest in that of the tests.
    for state in (state_dir_for_config(config), top / "rt" / "sealed"):
        for name, text in files.items():
            (state / "home" / name).parent.mkdir(parents=True, exist_ok=True)
            (state / "home" / name).write_text(text)
    # What the first ``sac`` of a new user makes before it knows any definition.
    for name in ("logging/runtime", "dev"):
        (top / "home" / ".scitex" / name).mkdir(parents=True)
    (top / "home/.scitex/dev/hosts.yaml").write_text("hosts: []\n")
    for day in (date.today(), date.today() + timedelta(days=1)):
        (top / f"home/.scitex/logging/runtime/scitex-{day}.log").touch()
    (top / "tmp").mkdir()
    env_save_restore.set("TMPDIR", str(top / "tmp"))
    kept, tempfile.tempdir = tempfile.tempdir, None
    yield config, path, (*place, state_dir_for_config(config).parent)
    tempfile.tempdir = kept


def _contents(*roots: Path) -> dict[str, bytes]:
    return {str(f): f.read_bytes() for r in roots for f in r.rglob("*") if f.is_file()}


@pytest.mark.parametrize("name", DRY)
def test_showing_a_valid_definition_writes_no_file(prepared, name):
    # Arrange
    config, path, roots = prepared
    before = (_everything(*roots), _contents(*roots))
    # Act
    DRY[name](config, path)
    # Assert
    assert (_everything(*roots), _contents(*roots)) == before


@pytest.mark.parametrize("name", [n for n in DRY if "short" not in n])
def test_showing_a_valid_definition_shows_it_without_a_secret(prepared, capfd, name):
    # Arrange
    config, path, _roots = prepared
    # Act
    text = str(DRY[name](config, path)) + "".join(capfd.readouterr())
    # Assert
    assert ("A_PLAIN=shown" in text, VALUE in text) == (True, False)


#: What the start of ``sac`` itself makes in an empty home: name -> its size, if known.
OWN_FILES = {"logging/runtime/scitex-DAY.log": 0, "dev/hosts.yaml": None}


@pytest.fixture
def first_use(prepared):
    """The home of somebody who never ran ``sac``; gives what ``name`` makes there."""
    config, path, roots = prepared
    own = roots[0] / "home" / ".scitex"
    for folder in ("logging", "dev"):
        shutil.rmtree(own / folder)

    def made(name: str) -> dict[str, bytes]:
        before = _contents(*roots)
        DRY[name](config, path)
        return {k: v for k, v in _contents(*roots).items() if before.get(k) != v}

    return own, made


@pytest.mark.parametrize("name", [n for n in DRY if "command" in n])
def test_the_first_look_makes_only_an_empty_log_and_the_host_list(first_use, name):
    # Arrange
    own, made = first_use
    # Act
    files = {
        re.sub(r"\d{4}-\d\d-\d\d", "DAY", os.path.relpath(path, own)): len(text)
        for path, text in made(name).items()
    }
    # Assert
    assert [f for f in files if OWN_FILES.get(f, -1) not in (None, files[f])] == []


@pytest.mark.parametrize("name", [n for n in DRY if "command" in n])
def test_the_first_look_leaves_no_sign_in_behind(first_use, name):
    # Arrange
    _own, made = first_use
    # Act
    texts = made(name).values()
    # Assert
    assert [text for text in texts if VALUE.encode() in text] == []


def test_keeping_log_files_out_makes_none_in_a_fresh_process(tmp_path):
    # Arrange: a process that has not set up any logging yet
    code = (
        "import logging\n"
        "from scitex_agent_container._sandbox import no_log_files\n"
        "with no_log_files(): logging.getLogger('unit').warning('seen')\n"
    )
    source = str(Path(_memory.__file__).parents[2])
    env = {**os.environ, "PYTHONPATH": source, "HOME": str(tmp_path)}
    env["SCITEX_DIR"] = str(tmp_path / ".scitex")
    # Act
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
    # Assert
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


#: Each way to name an image -> (what the definition says, what is shown of it).
#: ``{top}`` is the folder of the test, which is also the current folder.
IMAGES = {
    "ready file": ({"image": "{top}/ready.sif"}, "{top}/ready.sif"),
    "link to a file": ({"image": "{top}/link.sif"}, "{top}/ready.sif"),
    "missing file": ({"image": "{top}/gone.sif"}, None),
    "broken link": ({"image": "{top}/broken.sif"}, None),
    "link to itself": ({"image": "{top}/loop.sif"}, None),
    "sac image, not installed": ({"image": "sac-base"}, None),
    "sandbox folder": ({"image": "{top}/box"}, "{top}/box"),
    "link to a sandbox folder": ({"image": "{top}/box-link"}, "{top}/box"),
    "name of an ordinary folder": (
        {"image": "plain"},
        "<would be built from docker://plain>",
    ),
    "link to an ordinary folder": (
        {"image": "plain-link"},
        "<would be built from docker://plain-link>",
    ),
    "bare name": ({"image": "other"}, "<would be built from docker://other>"),
    "docker": (
        {"image": "docker://a.invalid/b:1"},
        "<would be built from docker://a.invalid/b:1>",
    ),
    "oras": (
        {"image": "oras://a.invalid/b:1"},
        "<would be built from oras://a.invalid/b:1>",
    ),
    "recipe": (
        {"def_file": "{top}/a.def", "image": "{top}/ready.sif"},
        "<would be built from {top}/a.def>",
    ),
    "missing recipe": ({"def_file": "{top}/gone.def", "image": "x"}, None),
}
#: The ways to look at an agent, in memory (the first four) or on a disk.
LOOKS = {
    "in memory, sac agents start --dry-run": (True, DRY["sac agents start --dry-run"]),
    "in memory, TUI dry run": (True, DRY["TUI dry run"]),
    "in memory, explain": (True, DRY["explain"]),
    "in memory, explain, short": (True, DRY["explain, short"]),
    "TUI dry run": (False, DRY["TUI dry run"]),
    "container dry run": (False, DRY["container dry run"]),
    "explain": (False, DRY["explain"]),
}


@pytest.fixture
def images(prepared, env_save_restore):
    """The images above, and an ``apptainer`` that only notes that it was called."""
    config, path, roots = prepared
    top = roots[0]
    (top / "box" / ".singularity.d").mkdir(parents=True)
    (top / "plain").mkdir()
    (top / "a.def").write_text("Bootstrap: docker\n")
    for name, target in {
        "link.sif": "ready.sif",
        "broken.sif": "gone.sif",
        "loop.sif": "loop.sif",
        "box-link": "box",
        "plain-link": "plain",
    }.items():
        (top / name).symlink_to(target)
    (top / "bin").mkdir()
    fake = top / "bin" / "apptainer"
    fake.write_text(f'#!/bin/sh\necho "$@" >> {top}/calls\n')
    fake.chmod(0o755)
    env_save_restore.set("PATH", f"{top / 'bin'}:{os.environ['PATH']}")
    shutil.rmtree(state_dir_for_config(config) / "images", ignore_errors=True)
    here = os.getcwd()
    os.chdir(top)
    yield config, path, roots
    os.chdir(here)
    shutil.rmtree(state_dir_for_config(config) / "images", ignore_errors=True)


def _looked(images, look: str, image: str) -> tuple[dict, dict, Path]:
    """Look at an agent with ``image``: all files before and after, its state."""
    _config, _path, roots = images
    in_memory, entry = LOOKS[look]
    named = {k: v.format(top=roots[0]) for k, v in IMAGES[image][0].items()}
    path = _definition(roots[:2], {"apptainer": named})
    config = load_config(str(path))
    config.sandbox = config.sandbox if in_memory else None
    before = _everything(*roots)
    entry(config, path)
    return before, _everything(*roots), state_dir_for_config(config)


@pytest.mark.parametrize("image", IMAGES)
@pytest.mark.parametrize("look", LOOKS)
def test_looking_at_an_agent_never_builds_or_pulls_its_image(images, look, image):
    # Arrange
    calls = images[2][0] / "calls"
    # Act
    _looked(images, look, image)
    # Assert
    assert not calls.exists()


@pytest.mark.parametrize("image", IMAGES)
@pytest.mark.parametrize("look", LOOKS)
def test_looking_at_an_agent_makes_no_image_folder(images, look, image):
    # Arrange
    wanted = (images, look, image)
    # Act
    _before, _after, state = _looked(*wanted)
    # Assert
    assert not (state / "images").exists()


@pytest.mark.parametrize("image", IMAGES)
@pytest.mark.parametrize("look", [name for name in LOOKS if LOOKS[name][0]])
def test_looking_at_an_agent_in_memory_changes_no_file(images, look, image):
    # Arrange
    wanted = (images, look, image)
    # Act
    before, after, _state = _looked(*wanted)
    # Assert
    assert after == before


@pytest.mark.parametrize("image", IMAGES)
def test_an_image_that_is_not_there_is_named_as_such(images, image):
    # Arrange
    named, shown = IMAGES[image]
    top = images[2][0]
    named = {k: v.format(top=top) for k, v in named.items()}
    config = load_config(str(_definition(images[2][:2], {"apptainer": named})))
    wanted = shown or f"<not resolved: {next(iter(named.values()))}>"
    # Act
    argv = in_memory_argv(config)
    # Assert
    assert wanted.format(top=top) in argv
