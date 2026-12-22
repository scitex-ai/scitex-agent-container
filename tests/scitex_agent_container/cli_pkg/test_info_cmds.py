"""Tests for ``cli_pkg.info_cmds`` (find, tail, list-python-apis).

PA-306 no-mocks rewrite. The previous version monkeypatched
``Registry``, ``Path.home``, ``get_api_tree``, and ``chdir``. This
version exercises real production collaborators:

* ``Registry`` is redirected to ``tmp_path`` via the documented
  ``SCITEX_AGENT_CONTAINER_REGISTRY_DIR`` env var; the module is
  reloaded so the module-level ``REGISTRY_DIR`` picks up the new
  value. ``info_cmds`` imports ``Registry`` lazily inside
  ``_tail_one``, so the reload is honoured without a re-bind. Real
  reload, no monkeypatch.
* ``Path.home()`` is redirected by setting ``HOME`` via the shared
  ``env_save_restore`` fixture. ``pathlib.Path.home()`` is documented
  to honour ``$HOME`` on POSIX -- a real env-based seam.
* ``list-python-apis`` runs ``get_api_tree`` against the *real*
  ``scitex_agent_container`` module -- no callable injection. Tests
  assert against shape invariants of the real public API (top-level
  module entry exists, type tags + indentation are formatted, verbose
  docstring slicing is applied).
* The ``find --dir DEFAULT`` test changes cwd by hand (real ``os.chdir``)
  with try/finally restore -- no ``monkeypatch.chdir``.
"""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from scitex_agent_container.cli_pkg.info_cmds import (
    _roles_default_dir,
    _tail_one,
    find,
    list_python_apis,
    roles,
    tail_session,
)
from tests.scitex_agent_container._helpers.explicit_spec import explicitize_yaml


@pytest.fixture(autouse=True)
def _instances_store(pg_schema: str):
    """A throwaway ``instances`` store for every test in this file.

    ``instances`` moved to the shared PostgreSQL store on 2026-08-28 and the
    verbs driven here read ``list_active_instances`` on every path, so the
    dependency belongs to the VERB rather than to any one case. Autouse
    rather than per-signature for that reason, and for one more: it keeps a
    NEW test in this file from silently resolving whatever store the process
    happens to point at.
    """
    yield

# ---------------------------------------------------------------------------
# Real-collaborator fixtures
# ---------------------------------------------------------------------------


def _write_spec_dir(tmp_path: Path, name: str, caps: str = "HPC,GPU") -> Path:
    """Write a v3-shaped spec.yaml at ``<tmp_path>/<name>/spec.yaml``."""
    d = tmp_path / name
    d.mkdir()
    spec = d / "spec.yaml"
    spec.write_text(
        explicitize_yaml("apiVersion: scitex-agent-container/v3\n"
        "kind: Agent\n"
        "metadata:\n"
        f"  labels:\n    capabilities: '{caps}'\n    machine: m1\n"
        "spec:\n  runtime: apptainer\n"
        "  host: ${HOSTNAME}\n"
        "  workdir: /home/agent/work\n"
        "  apptainer:\n    image: /x.sif\n    binds: []\n"
        "  claude:\n    model: sonnet\n"
        "  health:\n    enabled: true\n    interval: 60\n"
        "  restart:\n    policy: on-failure\n    max_retries: 3\n")
    )
    return spec


@pytest.fixture
def tmp_registry(tmp_path, env_save_restore):
    """Redirect the file-backed registry to ``tmp_path / registry``.

    Reloads ``_state.registry`` so its module-level ``REGISTRY_DIR``
    picks up the env var. ``info_cmds`` imports ``Registry`` lazily,
    so the reload is honoured automatically.

    ``reload_after_restore`` undoes that reload once the env is back: without
    it ``REGISTRY_DIR`` stays pinned at this test's (soon-deleted) tmp dir for
    the rest of the xdist worker's session.
    """
    reg = tmp_path / "registry"
    reg.mkdir()
    env_save_restore.set("SCITEX_AGENT_CONTAINER_REGISTRY_DIR", str(reg))
    import scitex_agent_container._state.registry as _reg

    importlib.reload(_reg)
    env_save_restore.reload_after_restore(_reg)
    yield reg


@pytest.fixture
def tmp_home(tmp_path, env_save_restore):
    """Redirect ``Path.home()`` to ``tmp_path`` via ``$HOME``.

    On POSIX, ``pathlib.Path.home()`` honours ``$HOME``. This is the
    real env-based seam -- no monkeypatch on ``Path``.
    """
    env_save_restore.set("HOME", str(tmp_path))
    # The suite points the runtime dir elsewhere; ``tail`` honours that setting.
    env_save_restore.set(
        "SCITEX_AGENT_CONTAINER_RUNTIME_DIR",
        str(tmp_path / ".scitex" / "agent-container" / "runtime"),
    )
    return tmp_path


def _register(reg_dir: Path, name: str) -> None:
    """Write a minimal real registry JSON entry for ``name``."""
    (reg_dir / f"{name}.json").write_text(
        json.dumps(
            {
                "name": name,
                "config": "",
                "pid": 1,
                "started_at": "2026-01-01T00:00:00Z",
                "screen": name,
            }
        )
    )


def _build_transcript(home_dir: Path, name: str, records: list[dict]) -> Path:
    """Write a real session.jsonl under ``~/.scitex/agent-container/runtime/<name>/``."""
    state_dir = home_dir / ".scitex" / "agent-container" / "runtime" / name
    state_dir.mkdir(parents=True)
    transcript = state_dir / "session.jsonl"
    transcript.write_text("\n".join(json.dumps(r) for r in records) + "\n")
    return transcript


# ===========================================================================
# find
# ===========================================================================


def test_find_no_matches_human_says_no_agents(tmp_path):
    # Arrange
    _write_spec_dir(tmp_path, "x", caps="other-thing")
    runner = CliRunner()
    # Act
    result = runner.invoke(find, ["HPC", "--dir", str(tmp_path)])
    # Assert
    assert "No agents" in result.output


def test_find_no_matches_human_exits_zero(tmp_path):
    # Arrange
    _write_spec_dir(tmp_path, "x", caps="other-thing")
    runner = CliRunner()
    # Act
    result = runner.invoke(find, ["HPC", "--dir", str(tmp_path)])
    # Assert
    assert result.exit_code == 0


def test_find_json_includes_matching_agent(tmp_path):
    # Arrange
    _write_spec_dir(tmp_path, "alpha", caps="HPC,GPU")
    _write_spec_dir(tmp_path, "beta", caps="GPU")
    runner = CliRunner()
    # Act
    result = runner.invoke(find, ["HPC", "--dir", str(tmp_path), "--json"])
    names = [m["name"] for m in json.loads(result.stdout)]
    # Assert
    assert "alpha" in names


def test_find_json_excludes_non_matching_agent(tmp_path):
    # Arrange
    _write_spec_dir(tmp_path, "alpha", caps="HPC,GPU")
    _write_spec_dir(tmp_path, "beta", caps="GPU")
    runner = CliRunner()
    # Act
    result = runner.invoke(find, ["HPC", "--dir", str(tmp_path), "--json"])
    names = [m["name"] for m in json.loads(result.stdout)]
    # Assert
    assert "beta" not in names


def test_find_table_renders_agent_name(tmp_path):
    # Arrange
    _write_spec_dir(tmp_path, "alpha", caps="HPC")
    runner = CliRunner()
    # Act
    result = runner.invoke(find, ["HPC", "--dir", str(tmp_path)])
    # Assert
    assert "alpha" in result.output


def test_find_table_renders_capability_label(tmp_path):
    # Arrange
    _write_spec_dir(tmp_path, "alpha", caps="HPC")
    runner = CliRunner()
    # Act
    result = runner.invoke(find, ["HPC", "--dir", str(tmp_path)])
    # Assert
    assert "HPC" in result.output


def test_find_skips_invalid_yaml_but_includes_valid(tmp_path):
    # Arrange -- one valid spec next to one malformed YAML; the bad
    # config is silently skipped (real ``load_config`` raises, the
    # production ``try/except`` continues).
    _write_spec_dir(tmp_path, "ok", caps="HPC")
    bad = tmp_path / "broken"
    bad.mkdir()
    (bad / "spec.yaml").write_text("not: valid: yaml: ---")
    runner = CliRunner()
    # Act
    result = runner.invoke(find, ["HPC", "--dir", str(tmp_path), "--json"])
    names = [m["name"] for m in json.loads(result.stdout)]
    # Assert
    assert "ok" in names


def test_find_default_dir_is_cwd(tmp_path):
    # Arrange -- real chdir + try/finally restore (no monkeypatch.chdir).
    _write_spec_dir(tmp_path, "ad", caps="X")
    saved_cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        runner = CliRunner()
        # Act
        result = runner.invoke(find, ["X", "--json"])
        data = json.loads(result.stdout)
        # Assert
        assert any(m["name"] == "ad" for m in data)
    finally:
        os.chdir(saved_cwd)


def test_find_search_path_not_a_dir_returns_empty(tmp_path):
    # Arrange -- pointing ``--dir`` at a file instead of a directory.
    p = tmp_path / "not-a-dir"
    p.write_text("file")
    runner = CliRunner()
    # Act
    result = runner.invoke(find, ["X", "--dir", str(p), "--json"])
    # Assert
    assert json.loads(result.stdout) == []


# ===========================================================================
# _tail_one / tail
# ===========================================================================


def test_tail_one_missing_in_registry_returns_false(tmp_registry):
    # Arrange -- registry is empty (no JSON entry for "ghost").
    # Act
    ok = _tail_one("ghost", lines=5, show_tools=False, as_json=False, prefix=False)
    # Assert
    assert ok is False


def test_tail_one_no_transcript_file_returns_false(tmp_registry, tmp_home):
    # Arrange -- agent is registered but no session.jsonl on disk.
    _register(tmp_registry, "absent")
    # Act
    ok = _tail_one("absent", lines=5, show_tools=False, as_json=False, prefix=False)
    # Assert
    assert ok is False


def test_tail_one_renders_transcript_records_returns_true(tmp_registry, tmp_home):
    # Arrange
    _register(tmp_registry, "ag")
    _build_transcript(
        tmp_home,
        "ag",
        [
            {"type": "assistant", "text": "hello world"},
            {
                "type": "result",
                "session_id": "abcdefgh12345",
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cache_creation_input_tokens": 1,
                    "cache_read_input_tokens": 2,
                },
            },
            {"type": "error", "kind": "ToolError", "detail": "x"},
            {"type": "user_echo", "raw": "tool result raw"},
        ],
    )
    # Act
    ok = _tail_one("ag", lines=10, show_tools=True, as_json=False, prefix=False)
    # Assert
    assert ok is True


def test_tail_one_as_json_returns_true(tmp_registry, tmp_home):
    # Arrange
    _register(tmp_registry, "ag")
    _build_transcript(
        tmp_home,
        "ag",
        [{"type": "assistant", "text": "hi"}, {"bad": "no-type"}],
    )
    # Act
    ok = _tail_one("ag", lines=10, show_tools=False, as_json=True, prefix=False)
    # Assert
    assert ok is True


def test_tail_one_skips_invalid_jsonl_lines(tmp_registry, tmp_home):
    """A malformed JSONL line must be silently skipped, not crash."""
    # Arrange
    _register(tmp_registry, "ag")
    state_dir = tmp_home / ".scitex" / "agent-container" / "runtime" / "ag"
    state_dir.mkdir(parents=True)
    (state_dir / "session.jsonl").write_text(
        json.dumps({"type": "assistant", "text": "real"}) + "\nnot valid json line\n"
    )
    # Act
    ok = _tail_one("ag", lines=10, show_tools=False, as_json=False, prefix=True)
    # Assert
    assert ok is True


def test_tail_session_aggregates_exit_status_to_one(tmp_registry):
    """tail-session sums per-agent failure into exit code 1."""
    # Arrange -- empty registry, both names missing -> failure.
    runner = CliRunner()
    # Act
    result = runner.invoke(tail_session, ["a", "b"])
    # Assert
    assert result.exit_code == 1


# ===========================================================================
# Opencode tail (owned serve gateway, no session.jsonl)
# ===========================================================================


def _stub_opencode_messages(records):
    """Start a stub serve answering one session's message list."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path.startswith("/session/ses_stub1/message"):
                body = json.dumps(records).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _write_opencode_state(home_dir: Path, name: str, base_url: str) -> Path:
    """Write serve + session-map state for ``name`` under a fake ``$HOME``."""
    state_dir = home_dir / ".scitex" / "agent-container" / "runtime" / name
    state_dir.mkdir(parents=True)
    (state_dir / "opencode-serve.json").write_text(json.dumps({"url": base_url}))
    (state_dir / "opencode-sessions.json").write_text(
        json.dumps({f"sac:{name}": "ses_stub1"})
    )
    return state_dir


def test_tail_one_opencode_renders_gateway_transcript(tmp_registry, tmp_home):
    # Arrange
    _register(tmp_registry, "oc")
    server = _stub_opencode_messages(
        [
            {"info": {"role": "user"}, "parts": [{"type": "text", "text": "hi"}]},
            {
                "info": {"role": "assistant"},
                "parts": [{"type": "text", "text": "hello"}],
            },
        ]
    )
    try:
        _write_opencode_state(tmp_home, "oc", f"http://127.0.0.1:{server.server_port}")
        # Act
        ok = _tail_one(
            "oc", lines=10, show_tools=False, as_json=False, prefix=False
        )
    finally:
        server.shutdown()
    # Assert
    assert ok is True


def test_tail_one_opencode_as_json_returns_true(tmp_registry, tmp_home):
    # Arrange
    _register(tmp_registry, "oc")
    server = _stub_opencode_messages(
        [{"info": {"role": "assistant"}, "parts": [{"type": "text", "text": "hi"}]}]
    )
    try:
        _write_opencode_state(tmp_home, "oc", f"http://127.0.0.1:{server.server_port}")
        # Act
        ok = _tail_one("oc", lines=10, show_tools=False, as_json=True, prefix=False)
    finally:
        server.shutdown()
    # Assert
    assert ok is True


def test_tail_one_opencode_without_session_returns_false(tmp_registry, tmp_home):
    # Arrange -- serve state exists but the agent never submitted a turn.
    _register(tmp_registry, "oc")
    state_dir = tmp_home / ".scitex" / "agent-container" / "runtime" / "oc"
    state_dir.mkdir(parents=True)
    (state_dir / "opencode-serve.json").write_text(
        json.dumps({"url": "http://127.0.0.1:1"})
    )
    # Act
    ok = _tail_one("oc", lines=10, show_tools=False, as_json=False, prefix=False)
    # Assert
    assert ok is False


# ===========================================================================
# Cross-host tail dispatch (state.db row on a peer → ssh + remote tail)
# ===========================================================================


@pytest.fixture
def remote_tail_env(tmp_path):
    """State.db redirect + peer config + SAC_HOST for cross-host tail."""
    import importlib
    import sys

    db = tmp_path / "state.db"
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "host:\n  fallback: hostname-short\npeers:\n  peer-x:\n    ssh: peer-x\n"
    )
    saved_db = os.environ.get("SCITEX_AGENT_CONTAINER_STATE_DB")
    saved_host = os.environ.get("SAC_HOST")
    saved_cfg = os.environ.get("SCITEX_AGENT_CONTAINER_CONFIG")
    saved_path = os.environ.get("PATH", "")
    os.environ["SCITEX_AGENT_CONTAINER_STATE_DB"] = str(db)
    os.environ["SAC_HOST"] = "lead-host"
    os.environ["SCITEX_AGENT_CONTAINER_CONFIG"] = str(cfg)
    # ssh shim
    bin_dir = tmp_path / "_shim_bin"
    bin_dir.mkdir(exist_ok=True)
    log = bin_dir / "ssh.argv.jsonl"
    payload = "REMOTE_TRANSCRIPT_LINE_1\nREMOTE_TRANSCRIPT_LINE_2\n"
    script = bin_dir / "ssh"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"with open({json.dumps(str(log))}, 'a') as fh:\n"
        "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"sys.stdout.write({json.dumps(payload)})\n"
        "sys.exit(0)\n"
    )
    script.chmod(0o755)
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{saved_path}"
    import scitex_agent_container._state.state_store as _state_store_mod

    importlib.reload(_state_store_mod)
    from scitex_agent_container._state.state_store import record_instance_start

    record_instance_start(name="zeta", host="peer-x", a2a_port=18888)
    try:
        yield {"tmp": tmp_path, "bin": bin_dir, "log": log}
    finally:
        for k, v in (
            ("SCITEX_AGENT_CONTAINER_STATE_DB", saved_db),
            ("SAC_HOST", saved_host),
            ("SCITEX_AGENT_CONTAINER_CONFIG", saved_cfg),
        ):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        os.environ["PATH"] = saved_path
        importlib.reload(_state_store_mod)


def _ssh_invocations(log):
    if not log.exists():
        return []
    return [json.loads(ln) for ln in log.read_text().splitlines() if ln.strip()]


def test_cross_host_tail_returns_true(remote_tail_env):
    # Arrange
    from scitex_agent_container.cli_pkg.info_cmds import _tail_one

    # Act
    ok = _tail_one("zeta", lines=5, show_tools=False, as_json=False, prefix=False)
    # Assert
    assert ok is True


def test_cross_host_tail_ssh_argv_targets_peer(remote_tail_env, capsys):
    # Arrange
    from scitex_agent_container.cli_pkg.info_cmds import _tail_one

    # Act
    _tail_one("zeta", lines=5, show_tools=False, as_json=False, prefix=False)
    argv = _ssh_invocations(remote_tail_env["log"])[-1]
    # Assert
    assert "peer-x" in argv


def test_cross_host_tail_ssh_argv_carries_tail_verb(remote_tail_env, capsys):
    # Arrange
    from scitex_agent_container.cli_pkg.info_cmds import _tail_one

    # Act
    _tail_one("zeta", lines=5, show_tools=False, as_json=False, prefix=False)
    argv = " ".join(_ssh_invocations(remote_tail_env["log"])[-1])
    # Assert
    assert "sac agents tail zeta" in argv


def test_cross_host_tail_prints_peer_output(remote_tail_env, capsys):
    # Arrange
    from scitex_agent_container.cli_pkg.info_cmds import _tail_one

    # Act
    _tail_one("zeta", lines=5, show_tools=False, as_json=False, prefix=False)
    captured = capsys.readouterr()
    # Assert
    assert "REMOTE_TRANSCRIPT_LINE_1" in captured.out


# ===========================================================================
# list-python-apis -- runs against the REAL scitex_agent_container module
# ===========================================================================


def test_list_python_apis_json_exits_zero():
    # Arrange
    runner = CliRunner()
    # Act -- real get_api_tree walks the real package
    result = runner.invoke(list_python_apis, ["--json", "-d", "1"])
    # Assert
    assert result.exit_code == 0, result.output


def test_list_python_apis_json_includes_package_root():
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(list_python_apis, ["--json", "-d", "1"])
    data = json.loads(result.stdout)
    names = [row["Name"] for row in data]
    # Assert -- the real top-level module always appears at depth 0.
    assert "scitex_agent_container" in names


def test_list_python_apis_human_default_renders_type_tag():
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(list_python_apis, ["-d", "1"])
    # Assert -- at least one ``[M]`` tag appears in the rendered output.
    assert "[M]" in result.output


def test_list_python_apis_human_default_renders_legend():
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(list_python_apis, ["-d", "1"])
    # Assert
    assert "Legend:" in result.output


def test_list_python_apis_human_default_renders_load_config_function():
    # Arrange -- ``load_config`` is a real public API symbol at depth 1.
    runner = CliRunner()
    # Act
    result = runner.invoke(list_python_apis, ["-d", "1"])
    # Assert -- functions render as ``[F] <name>(<sig>)``.
    assert "[F] load_config" in result.output


def test_list_python_apis_verbose_renders_docstring_first_line():
    # Arrange -- ``load_config``'s real docstring starts with "Load and validate".
    runner = CliRunner()
    # Act
    result = runner.invoke(list_python_apis, ["-v", "-d", "1"])
    # Assert -- -v adds a ``    - <first-doc-line>`` annotation.
    assert "Load and validate" in result.output


def test_list_python_apis_double_verbose_renders_multiple_doc_lines():
    # Arrange -- ``load_config``'s real docstring spans multiple lines
    # ("Load and validate ..." then later "Only ...v3 is accepted.").
    runner = CliRunner()
    # Act
    result = runner.invoke(list_python_apis, ["-vv", "-d", "1"])
    # Assert -- -vv prints every docstring line, not just the first.
    assert "Only" in result.output


# ---------------------------------------------------------------------------
# `roles` — what every DEFINED agent is FOR
#
# The population under test is the specs on disk, deliberately: an earlier
# reading of this fleet counted RUNNING agents and under-reported by however
# many happened to be down. These fixtures are real spec dirs, so a listing
# that silently narrowed its population would fail here.


def _write_role_spec(
    tmp_path: Path, name: str, role: str = "project-maintainer", desc: str = ""
) -> Path:
    """Write a v3 spec carrying ``role`` / ``description`` labels."""
    d = tmp_path / name
    d.mkdir()
    spec = d / "spec.yaml"
    labels = f"    role: '{role}'\n"
    if desc:
        labels += f"    description: '{desc}'\n"
    spec.write_text(
        explicitize_yaml(
            "apiVersion: scitex-agent-container/v3\n"
            "kind: Agent\n"
            "metadata:\n"
            f"  labels:\n{labels}    machine: m1\n"
            "spec:\n  runtime: apptainer\n"
            "  host: ${HOSTNAME}\n"
            "  workdir: /home/agent/work\n"
            "  apptainer:\n    image: /x.sif\n    binds: []\n"
            "  claude:\n    model: sonnet\n"
            "  health:\n    enabled: true\n    interval: 60\n"
            "  restart:\n    policy: on-failure\n    max_retries: 3\n"
        )
    )
    return spec


def test_roles_counts_every_defined_spec(tmp_path):
    # Arrange
    for n in ("alpha", "beta", "gamma"):
        _write_role_spec(tmp_path, n)
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--json"])
    # Assert
    assert json.loads(result.stdout)["total"] == 3


def test_roles_skips_underscore_scaffolding(tmp_path):
    # Arrange
    _write_role_spec(tmp_path, "alpha")
    _write_role_spec(tmp_path, "_template_python_developer")
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--json"])
    names = [a["name"] for a in json.loads(result.stdout)["agents"]]
    # Assert
    assert "_template_python_developer" not in names


def test_roles_reports_the_declared_role(tmp_path):
    # Arrange
    _write_role_spec(tmp_path, "alpha", role="infra-maintainer")
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--json"])
    agents = json.loads(result.stdout)["agents"]
    # Assert
    assert agents[0]["role"] == "infra-maintainer"


def test_roles_counts_only_specs_that_declare_a_description(tmp_path):
    # Arrange
    _write_role_spec(tmp_path, "alpha", desc="does the thing")
    _write_role_spec(tmp_path, "beta")
    _write_role_spec(tmp_path, "gamma")
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--json"])
    # Assert
    assert json.loads(result.stdout)["described"] == 1


def test_roles_missing_lists_the_undescribed_specs(tmp_path):
    # Arrange
    _write_role_spec(tmp_path, "alpha", desc="does the thing")
    _write_role_spec(tmp_path, "beta")
    _write_role_spec(tmp_path, "gamma")
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--missing", "--json"])
    names = sorted(a["name"] for a in json.loads(result.stdout)["agents"])
    # Assert
    assert names == ["beta", "gamma"]


def test_roles_missing_excludes_the_described_spec(tmp_path):
    # Arrange
    _write_role_spec(tmp_path, "alpha", desc="does the thing")
    _write_role_spec(tmp_path, "beta")
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--missing", "--json"])
    names = [a["name"] for a in json.loads(result.stdout)["agents"]]
    # Assert
    assert "alpha" not in names


def test_roles_keeps_the_total_honest_while_missing_is_filtered(tmp_path):
    # Arrange — --missing narrows the ROWS, never the denominator, or the
    # coverage figure would read 0/2 for a fleet that is half documented.
    _write_role_spec(tmp_path, "alpha", desc="does the thing")
    _write_role_spec(tmp_path, "beta")
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--missing", "--json"])
    # Assert
    assert json.loads(result.stdout)["total"] == 2


def test_roles_reports_an_unreadable_spec_rather_than_dropping_it(tmp_path):
    # Arrange
    _write_role_spec(tmp_path, "alpha")
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "spec.yaml").write_text("this: [is, not: valid\n  yaml: ::::\n")
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--json"])
    unreadable = [
        a["name"] for a in json.loads(result.stdout)["agents"] if a["unreadable"]
    ]
    # Assert
    assert unreadable == ["broken"]


def test_roles_human_output_marks_an_undeclared_description(tmp_path):
    # Arrange
    _write_role_spec(tmp_path, "alpha")
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path)])
    # Assert
    assert "undeclared" in result.output


def test_roles_empty_dir_exits_zero(tmp_path):
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(roles, ["--dir", str(tmp_path), "--json"])
    # Assert
    assert result.exit_code == 0


# ---------------------------------------------------------------------------
# `roles` default directory — the container-vs-host resolution
#
# fleet_agents_dir() falls back to the user's home, which inside a container is
# /home/agent and does not hold the fleet registry: the listing reported 0
# agents from exactly the place agents run. The launcher injects
# SCITEX_AGENT_CONTAINER_YAML_DIRS naming the real registry, so that is the
# fallback these tests pin.


def test_roles_default_dir_uses_yaml_dirs_when_agents_dir_is_unset(
    tmp_path, env_save_restore
):
    # Arrange
    registry = tmp_path / "registry"
    registry.mkdir()
    os.environ.pop("SCITEX_AGENT_CONTAINER_AGENTS_DIR", None)
    os.environ["SCITEX_AGENT_CONTAINER_YAML_DIRS"] = str(registry)
    # Act
    resolved = _roles_default_dir()
    # Assert
    assert resolved == registry


def test_roles_default_dir_skips_a_yaml_dirs_entry_that_does_not_exist(
    tmp_path, env_save_restore
):
    # Arrange — a stale first entry must not pin the listing to a missing dir
    registry = tmp_path / "registry"
    registry.mkdir()
    os.environ.pop("SCITEX_AGENT_CONTAINER_AGENTS_DIR", None)
    os.environ["SCITEX_AGENT_CONTAINER_YAML_DIRS"] = (
        f"{tmp_path / 'gone'}:{registry}"
    )
    # Act
    resolved = _roles_default_dir()
    # Assert
    assert resolved == registry


def test_roles_default_dir_prefers_the_agents_dir_variable(tmp_path, env_save_restore):
    # Arrange — the primary variable wins over the launcher's fallback
    primary = tmp_path / "primary"
    primary.mkdir()
    fallback = tmp_path / "fallback"
    fallback.mkdir()
    os.environ["SCITEX_AGENT_CONTAINER_AGENTS_DIR"] = str(primary)
    os.environ["SCITEX_AGENT_CONTAINER_YAML_DIRS"] = str(fallback)
    # Act
    resolved = _roles_default_dir()
    # Assert
    assert resolved == primary


def test_roles_default_dir_ignores_an_empty_yaml_dirs(tmp_path, env_save_restore):
    # Arrange — an empty value must not resolve to Path('') / the cwd
    os.environ.pop("SCITEX_AGENT_CONTAINER_AGENTS_DIR", None)
    os.environ["SCITEX_AGENT_CONTAINER_YAML_DIRS"] = ""
    # Act
    resolved = _roles_default_dir()
    # Assert
    assert resolved != Path("")
