"""ADR-0033: loading a neutral layer and merging user + project layers."""

from __future__ import annotations

import os

import pytest

from scitex_agent_container._neutral_config import (
    NeutralConfigError,
    load_layer,
    merge_layers,
)

from ._layer_fixture import make_layer


def test_load_layer_finds_agents_md(user_layer):
    # Arrange
    layer = user_layer
    # Act
    name = layer.agents_md.name
    # Assert
    assert name == "AGENTS.md"


def test_load_layer_lists_extra_docs_but_not_agents_md(user_layer):
    # Arrange
    layer = user_layer
    # Act
    docs = set(layer.docs)
    # Assert
    assert docs == {"RTK.md"}


def test_load_layer_reads_hook_events_in_order(user_layer):
    # Arrange
    layer = user_layer
    # Act
    events = [h.event for h in layer.hooks]
    # Assert
    assert events == ["pre_tool", "claude:WorktreeCreate", "codex:Weird"]


def test_unknown_neutral_event_is_rejected_with_file_and_index(tmp_path):
    # Arrange
    root = make_layer(
        tmp_path / "u", hooks=[{"name": "x", "event": "pretool", "command": "c"}]
    )
    # Act
    loading = pytest.raises(
        NeutralConfigError, match=r"hooks\.yaml: hooks\[0\] event 'pretool'"
    )
    # Assert
    with loading:
        load_layer(root)


def test_duplicate_hook_name_is_rejected(tmp_path):
    # Arrange
    hook = {"name": "x", "event": "stop", "command": "c"}
    root = make_layer(tmp_path / "u", hooks=[hook, hook])
    # Act
    loading = pytest.raises(NeutralConfigError, match="duplicate hook name 'x'")
    # Assert
    with loading:
        load_layer(root)


def test_missing_layer_dir_is_an_empty_layer(tmp_path):
    # Arrange
    root = tmp_path / "absent"
    # Act
    layer = load_layer(root)
    # Assert
    assert (layer.agents_md, layer.hooks, layer.skills) == (None, [], {})


@pytest.fixture
def merged(tmp_path):
    user = make_layer(
        tmp_path / "u",
        skills=("alpha", "beta"),
        settings={"model": "opus", "permissions": {"deny": ["Bash(rm -rf /)"]}},
    )
    project = make_layer(
        tmp_path / "p",
        skills=("alpha",),
        hooks=[],
        disable=["wt"],
        settings={"model": "haiku", "permissions": {"allow": ["Bash(make)"]}},
    )
    return merge_layers(load_layer(user), load_layer(project))


def test_project_skill_replaces_user_skill_of_same_name(merged, tmp_path):
    # Arrange
    expected = tmp_path / "p" / "skills" / "alpha"
    # Act
    actual = merged.skills["alpha"]
    # Assert
    assert actual == expected


def test_user_skill_absent_from_project_is_kept(merged, tmp_path):
    # Arrange
    expected = tmp_path / "u" / "skills" / "beta"
    # Act
    actual = merged.skills["beta"]
    # Assert
    assert actual == expected


def test_project_setting_wins(merged):
    # Arrange
    settings = merged.settings
    # Act
    model = settings["model"]
    # Assert
    assert model == "haiku"


def test_user_deny_rule_survives_project_settings(merged):
    # Arrange
    settings = merged.settings
    # Act
    permissions = settings["permissions"]
    # Assert
    assert permissions == {"deny": ["Bash(rm -rf /)"], "allow": ["Bash(make)"]}


def test_project_disables_user_hook_only_by_name(merged):
    # Arrange
    hooks = merged.hooks
    # Act
    names = [h.name for h in hooks]
    # Assert
    assert names == ["guard", "cx"]


# --- mcp.yaml, and errors that name the file but never show a value ---------


def _error(root) -> str:
    with pytest.raises(NeutralConfigError) as caught:
        load_layer(root)
    return str(caught.value)


def _layer_with(tmp_path, filename, text):
    root = make_layer(tmp_path / "u")
    (root / filename).write_text(text)
    return root


def test_project_null_removes_the_user_server(tmp_path):
    # Arrange
    user = _layer_with(
        tmp_path, "mcp.yaml", "servers: {a: {command: x}, b: {command: y}}"
    )
    project = make_layer(tmp_path / "p")
    (project / "mcp.yaml").write_text("servers: {a: null}")
    # Act
    layer = merge_layers(load_layer(user), load_layer(project))
    # Assert
    assert layer.mcp_servers == {"b": {"command": "y"}}


needs_normal_user = pytest.mark.skipif(
    os.geteuid() == 0, reason="root can read everything"
)
BROKEN_MCP = {
    "bad yaml": "servers:\n  a:\n    env: {TOKEN: tok-SECRET\n  b: [",
    "undefined alias": "servers: {a: {env: {TOKEN: *tok-SECRET}}}",
    "server is text": "servers: {a: tok-SECRET}",
    "env is text": "servers: {a: {command: x, env: tok-SECRET}}",
    "headers is text": "servers: {a: {transport: http, url: u, headers: tok-SECRET}}",
    "env is a list": "servers: {a: {command: x, env: [TOKEN=tok-SECRET]}}",
    "no command": "servers: {a: {env: {TOKEN: tok-SECRET}}}",
    "servers is a list": "servers: [tok-SECRET]",
    "bad date": "servers: {a: {env: {TOKEN: 2026-99-99}}} # tok-SECRET",
}


@pytest.mark.parametrize("text", BROKEN_MCP.values(), ids=BROKEN_MCP.keys())
def test_broken_mcp_file_is_named_in_the_error(tmp_path, text):
    # Arrange
    root = _layer_with(tmp_path, "mcp.yaml", text)
    # Act
    message = _error(root)
    # Assert
    assert str(root / "mcp.yaml") in message


@pytest.mark.parametrize("text", BROKEN_MCP.values(), ids=BROKEN_MCP.keys())
def test_broken_mcp_file_error_shows_no_value(tmp_path, text):
    # Arrange
    root = _layer_with(tmp_path, "mcp.yaml", text)
    # Act
    message = _error(root)
    # Assert
    assert "SECRET" not in message


def test_file_that_is_not_utf8_is_named(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "u")
    (root / "mcp.yaml").write_bytes(b"servers: \xff\xfe")
    # Act
    message = _error(root)
    # Assert
    assert str(root / "mcp.yaml") in message


@needs_normal_user
def test_unreadable_file_is_named(tmp_path):
    # Arrange
    root = _layer_with(tmp_path, "mcp.yaml", "servers: {}")
    (root / "mcp.yaml").chmod(0)
    # Act
    message = _error(root)
    # Assert
    assert str(root / "mcp.yaml") in message


@needs_normal_user
def test_unreadable_layer_folder_is_named(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "u")
    root.chmod(0)
    # Act
    try:
        message = _error(root)
    finally:
        root.chmod(0o700)
    # Assert
    assert str(root) in message


def test_broken_link_to_the_layer_is_named(tmp_path):
    # Arrange
    root = tmp_path / "u"
    root.symlink_to(tmp_path / "gone")
    # Act
    message = _error(root)
    # Assert
    assert str(root) in message


def test_external_skills_must_be_a_list(tmp_path):
    # Arrange
    root = _layer_with(tmp_path, "settings.yaml", "external_skills: scitex")
    # Act
    message = _error(root)
    # Assert
    assert message == f"{root / 'settings.yaml'}: 'external_skills' must be a list"


def test_hook_timeout_that_is_no_number_names_the_file(tmp_path):
    # Arrange
    hook = {"name": "x", "event": "stop", "command": "c", "timeout": "soon"}
    root = make_layer(tmp_path / "u", hooks=[hook])
    # Act
    message = _error(root)
    # Assert
    assert str(root / "hooks.yaml") in message
