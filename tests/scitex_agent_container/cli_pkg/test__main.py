"""Tests for ``cli_pkg._main`` -- top-level ``sac`` click entry point.

PA-306 no-mocks coverage closure. Collaborators are real:

* ``CliRunner`` invokes the real Click commands.
* A yield-based ``home_in_tmp`` fixture sets ``$HOME`` directly via
  ``os.environ`` (no ``monkeypatch``) so ``Path.home()`` lands in the
  test sandbox -- the install actually writes the drop-ins
  ``~/.local/share/bash-completion/completions/<binary>`` and must leave
  the real ``~/.bashrc`` / ``~/.zshrc`` under tmp_path untouched
  (scitex-ai/scitex-dev#1127).
* The off-tree ``PackageNotFoundError`` branch is exercised by passing
  a real ``importlib.metadata.version`` call pinned to a dist name
  that genuinely doesn't exist -- no monkey-patching.
"""

from __future__ import annotations

import os
import sys
from importlib.metadata import version as real_version_lookup

import click
import pytest
from click.testing import CliRunner

from scitex_agent_container.cli_pkg._main import (
    _MainGroup,
    _pkg_version,
    cli_entry_point,
    main,
)

# ---------------------------------------------------------------------------
# Fixtures (yield-based, no monkeypatch)
# ---------------------------------------------------------------------------


@pytest.fixture
def home_in_tmp(tmp_path):
    """Point Path.home() at tmp_path by overriding HOME / USERPROFILE.

    Yield-based: restores prior env values on teardown so the global
    process env isn't permanently mutated. No ``monkeypatch``.
    """
    # Arrange
    keys = (
        "HOME",
        "USERPROFILE",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "BASH_COMPLETION_USER_DIR",
    )
    prior = {k: os.environ.get(k) for k in keys}
    os.environ["HOME"] = str(tmp_path)
    os.environ["USERPROFILE"] = str(tmp_path)
    for k in keys[2:]:
        os.environ.pop(k, None)
    try:
        yield tmp_path
    finally:
        for k, v in prior.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@pytest.fixture
def saved_argv():
    """Save and restore ``sys.argv`` without monkeypatch."""
    original = list(sys.argv)
    try:
        yield
    finally:
        sys.argv[:] = original


# ---------------------------------------------------------------------------
# _pkg_version: installed + fallback
# ---------------------------------------------------------------------------


def test_pkg_version_returns_installed_string():
    # Arrange
    # (package is installed in the venv; no setup needed)
    # Act
    result = _pkg_version()
    # Assert
    assert isinstance(result, str) and result != ""


def test_pkg_version_falls_back_to_dev_off_tree():
    # Arrange: a real importlib.metadata.version call pinned to a
    # genuinely uninstalled dist name -- this raises
    # PackageNotFoundError when invoked from inside _pkg_version.
    def real_lookup_for_missing_dist(_name):
        return real_version_lookup("no-such-dist-name-sac-test-only")

    # Act
    result = _pkg_version(lookup=real_lookup_for_missing_dist)
    # Assert
    assert result == "dev"


# ---------------------------------------------------------------------------
# Top-level group surface
# ---------------------------------------------------------------------------


def test_help_lists_completion_commands():
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["--help"])
    # Assert
    assert "install-shell-completion" in result.output


def test_no_subcommand_prints_help():
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, [])
    # Assert
    assert "SciTeX Agent Container" in result.output


def test_help_recursive_flag_runs():
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["--help-recursive"])
    # Assert
    assert result.exit_code == 0


def test_json_flag_falls_through_to_help():
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["--json"])
    # Assert
    assert result.exit_code == 0


def test_list_commands_includes_install_completion():
    # Arrange
    group = _MainGroup()
    ctx = click.Context(group)
    # Act
    names = group.list_commands(ctx)
    # Assert
    assert "install-shell-completion" in names


def test_list_commands_includes_print_completion():
    # Arrange
    group = _MainGroup()
    ctx = click.Context(group)
    # Act
    names = group.list_commands(ctx)
    # Assert
    assert "print-shell-completion" in names


# ---------------------------------------------------------------------------
# Completion install -- drop-ins only, never an rc edit
# ---------------------------------------------------------------------------

_RC_TEXT = "# user rc\n"


def _completions(home):
    return home / ".local" / "share" / "bash-completion" / "completions"


def test_dry_run_names_both_dropins_and_writes_nothing(home_in_tmp):
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["install-shell-completion", "--dry-run", "-y"])
    # Assert
    assert (
        str(_completions(home_in_tmp) / "scitex-agent-container") in result.output,
        str(_completions(home_in_tmp) / "sac") in result.output,
        (home_in_tmp / ".local").exists(),
        (home_in_tmp / ".bashrc").exists(),
    ) == (True, True, False, False)


def test_install_writes_one_dropin_per_binary(home_in_tmp):
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["install-shell-completion", "--shell", "bash", "-y"])
    # Assert
    assert (
        result.exit_code,
        "_SCITEX_AGENT_CONTAINER_COMPLETE"
        in (_completions(home_in_tmp) / "scitex-agent-container").read_text(),
        "_SAC_COMPLETE" in (_completions(home_in_tmp) / "sac").read_text(),
    ) == (0, True, True)


def test_install_leaves_rc_files_untouched(home_in_tmp):
    # Arrange
    for name in (".bashrc", ".zshrc"):
        (home_in_tmp / name).write_text(_RC_TEXT)
    runner = CliRunner()
    # Act
    runner.invoke(main, ["install-shell-completion", "--shell", "bash", "-y"])
    runner.invoke(main, ["install-shell-completion", "--shell", "zsh", "-y"])
    # Assert
    assert (
        (home_in_tmp / ".bashrc").read_text(),
        (home_in_tmp / ".zshrc").read_text(),
    ) == (_RC_TEXT, _RC_TEXT)


def test_zsh_install_writes_site_functions(home_in_tmp):
    # Arrange
    site = home_in_tmp / ".local" / "share" / "zsh" / "site-functions"
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["install-shell-completion", "--shell", "zsh", "-y"])
    # Assert
    assert (result.exit_code, (site / "_sac").read_text().startswith("#compdef")) == (
        0,
        True,
    )


def test_legacy_sac_rc_line_is_reported_not_edited(home_in_tmp):
    # Arrange: the line sac's old installer appended.
    legacy = (
        f"[ -f {home_in_tmp}/.scitex/agent-container/runtime/completion/sac ] && "
        f"source {home_in_tmp}/.scitex/agent-container/runtime/completion/sac  "
        "# sac-completion: sac"
    )
    rc = home_in_tmp / ".bashrc"
    rc.write_text(legacy + "\n")
    runner = CliRunner()
    # Act
    runner.invoke(main, ["install-shell-completion", "--shell", "bash", "-y"])
    # Assert: the rc is byte-identical; nothing appended or stripped.
    assert rc.read_text() == legacy + "\n"


def test_install_refuses_completion_dir_inside_a_git_work_tree(home_in_tmp):
    # Arrange: a real dotfiles repo manages ~/.local/share/bash-completion.
    import subprocess

    dotfiles = home_in_tmp / "dotfiles"
    subprocess.run(["git", "init", "-q", str(dotfiles)], check=True)
    (dotfiles / "bash-completion").mkdir()
    (home_in_tmp / ".local" / "share").mkdir(parents=True)
    (home_in_tmp / ".local" / "share" / "bash-completion").symlink_to(
        dotfiles / "bash-completion"
    )
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["install-shell-completion", "--shell", "bash", "-y"])
    # Assert
    assert (result.exit_code, list((dotfiles / "bash-completion").iterdir())) == (
        1,
        [],
    )


# ---------------------------------------------------------------------------
# Lazy resolve + completion attach
# ---------------------------------------------------------------------------


def test_resolve_lazy_attach_is_idempotent():
    # Arrange
    group = _MainGroup()
    # Act
    first = group._resolve_lazy("install-shell-completion")
    second = group._resolve_lazy("install-shell-completion")
    # Assert
    assert first is second


def test_resolve_lazy_returns_unknown_as_none():
    # Arrange
    group = _MainGroup()
    # Act
    result = group._resolve_lazy("definitely-not-a-real-command")
    # Assert
    assert result is None


# ---------------------------------------------------------------------------
# cli_entry_point dispatch
# ---------------------------------------------------------------------------


def test_cli_entry_point_runs_main_without_on_flag(saved_argv):
    # Arrange
    sys.argv[:] = ["sac", "--help"]
    # Act
    run = cli_entry_point
    # Assert
    with pytest.raises(SystemExit):
        run()


def test_cli_entry_point_rejects_malformed_on_flag(saved_argv):
    # Arrange: bare ``--on`` with no value is a UsageError from split_on_flag.
    sys.argv[:] = ["sac", "--on"]
    # Act
    run = cli_entry_point
    # Assert
    with pytest.raises(SystemExit):
        run()


# ---------------------------------------------------------------------------
# WI-6 — ``sac channel`` tombstone regression guard (handoff §6)
#
# Per HANDOFF_AGENT_COMMS_2026-05-19.md §6 (WI-6 "Delete deprecated
# tombstones"): the ``sac channel send`` group was a ``[DEPRECATED]``
# back-compat surface duplicating ``sac peer post-turn`` (same outcome,
# different transport). No live in-repo caller. Deleted on this branch.
# These tests assert the tombstone stays gone — adding ``channel`` back
# would have to land with a new behaviour test, not as a back-compat
# re-introduction.
# ---------------------------------------------------------------------------


def test_channel_group_module_is_deleted() -> None:
    """The ``scitex_agent_container.cli_pkg.channel_group`` module is
    no longer importable. The tombstone is fully removed (handoff §6).
    """
    # Arrange
    import importlib

    target = "scitex_agent_container.cli_pkg.channel_group"
    # Act
    try:
        importlib.import_module(target)
    except ModuleNotFoundError:
        importable = False
    else:
        importable = True
    # Assert
    assert importable is False


def test_main_cli_does_not_advertise_channel_command() -> None:
    """``sac --help`` text must not mention ``channel`` — it would be a
    surfaced tombstone (handoff §0 Hard rules).
    """
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["--help"])
    # Assert
    assert "channel" not in result.output.lower(), result.output


def test_sac_channel_invocation_is_unknown_command() -> None:
    """``sac channel send`` must exit non-zero — the group is gone.
    Click reports 'No such command' for the unknown noun.
    """
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["channel", "send", "alpha", "hi"])
    # Assert
    assert result.exit_code != 0


def test_lazy_commands_does_not_register_channel() -> None:
    """The LazyGroup mapping must not list ``channel`` either."""
    # Arrange
    keys = set(_MainGroup.LAZY_COMMANDS.keys())
    # Act
    has_channel = "channel" in keys
    # Assert
    assert has_channel is False


def test_main_cli_module_imports_cleanly() -> None:
    """Guard: if someone removes ``channel_group`` but leaves a dangling
    reference in ``_main.py``, every CLI invocation breaks at import
    time. Catch it here rather than in every other test."""
    # Arrange
    import importlib

    target = "scitex_agent_container.cli_pkg._main"
    # Act
    try:
        mod = importlib.import_module(target)
    except Exception as exc:  # noqa: BLE001
        mod = None
        err: Exception | None = exc
    else:
        err = None
    # Assert
    assert mod is not None, f"_main import failed: {err!r}"


def _commands(command, path=()):
    yield path, command
    if isinstance(command, click.Group):
        context = click.Context(command)
        for name in command.list_commands(context):
            child = command.get_command(context, name)
            if child is not None:
                yield from _commands(child, (*path, name))


def test_no_command_exposes_force():
    # Arrange
    command_tree = main
    # Act
    exposed = [
        " ".join(path)
        for path, command in _commands(command_tree)
        for parameter in command.params
        if isinstance(parameter, click.Option) and "--force" in parameter.opts
    ]
    # Assert
    assert exposed == []


@pytest.mark.parametrize("verb", ["start", "stop", "restart", "forget"])
def test_agent_commands_reject_force_before_mutating(verb):
    # Arrange
    runner = CliRunner()
    # Act
    result = runner.invoke(main, ["agents", verb, "example", "--force", "-y"])
    # Assert
    assert (
        result.exit_code,
        "No such option" in result.output,
        "--force" in result.output,
    ) == (2, True, True)


def test_shared_scaffold_backend_refuses_force_and_preserves_existing_spec(tmp_path):
    # Arrange
    from scitex_agent_container.cli_pkg._create import scaffold_agent

    spec = tmp_path / "example" / "spec.yaml"
    spec.parent.mkdir()
    spec.write_text("operator-authored spec\n")
    refusal = ""
    # Act
    try:
        scaffold_agent("example", base_dir=tmp_path, force=True)
    except click.ClickException as exc:
        refusal = str(exc)
    # Assert
    assert ("force is unsupported" in refusal, spec.read_text()) == (
        True,
        "operator-authored spec\n",
    )


def test_shared_forget_backend_refuses_force_before_store_access():
    # Arrange
    from scitex_agent_container.cli_pkg.lifecycle._forget import _forget_one

    refusal = ""
    # Act
    try:
        _forget_one("example", force=True, dry_run=False)
    except click.ClickException as exc:
        refusal = str(exc)
    # Assert
    assert "force is unsupported" in refusal
