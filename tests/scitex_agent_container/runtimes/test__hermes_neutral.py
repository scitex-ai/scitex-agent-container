"""ADR-0033: the shared agent folder reaches Hermes profiles, but no sealed run.

The profile tests run the real materializer on real spec, ``to_home`` and
shared folders in a temporary directory; only environment variables are set.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest
import yaml

from scitex_agent_container._neutral_config import NeutralConfigError, load_layer
from scitex_agent_container._sandbox import parse_sandbox
from scitex_agent_container.config import AgentConfig
from scitex_agent_container.config._provider_types import ProviderSpec
from scitex_agent_container.runtimes import _hermes_profile as profile
from scitex_agent_container.runtimes._hermes_neutral import (
    MARKER,
    SKILLS_DIR,
    materialize_neutral_skills,
    neutral_layer_for,
)
from tests.scitex_agent_container._neutral_config._layer_fixture import make_layer

SHARED = {
    "tools": {
        "command": "shared",
        "args": ["serve"],
        "env": {"KEEP": "1", "TOKEN": "${SHARED_TOKEN}"},
    },
    "web": {
        "transport": "http",
        "url": "https://example.invalid/mcp",
        "headers": {"Authorization": "Bearer ${WEB_TOKEN}"},
    },
}


@pytest.fixture
def env():
    """Set real environment variables for one test; restore them afterwards."""
    saved: dict[str, str | None] = {}

    def set_var(name: str, value: str) -> None:
        saved.setdefault(name, os.environ.get(name))
        os.environ[name] = value

    yield set_var
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


@pytest.fixture
def shared(env, tmp_path):
    """The user's shared folder: two skills and two MCP servers."""
    root = make_layer(tmp_path / "shared", skills=("alpha", "beta"))
    (root / "mcp.yaml").write_text(yaml.safe_dump({"servers": SHARED}))
    env("SAC_AGENTS_DIR", str(root))
    return root


@pytest.fixture
def agent(env, tmp_path):
    """Build an agent from real files; ``mcp`` is its own ``.mcp.json``."""
    pool = tmp_path / "empty-pool.src"
    pool.write_text("")
    env("SAC_SECRETS_ENVRC", str(pool))
    env("SAC_USER_TO_HOME_BASELINE", "/nonexistent")
    env("SAC_TO_HOME_BASELINE", "/nonexistent")
    env("SAC_HOST_CLAUDE_DIR", "/nonexistent")
    env("SHARED_TOKEN", "tok-SECRET")
    env("QWEN_KEY", "engine-key")

    def build(*, mcp=None, sealed=False, workdir=None, **fields):
        spec_dir = tmp_path / "agents" / "reader"
        (spec_dir / "to_home").mkdir(parents=True)
        (spec_dir / "to_home" / "AGENTS.md").write_text("You read papers.\n")
        if mcp is not None:
            (spec_dir / "to_home" / ".mcp.json").write_text(
                json.dumps({"mcpServers": mcp})
            )
        config = AgentConfig(
            name="reader",
            harness="hermes",
            runtime="tui",
            workdir=str(workdir or "/nonexistent/work"),
            config_path=str(spec_dir / "spec.yaml"),
            to_home_layers=["per-agent"],
            **fields,
        )
        config.engine_key = "qwen"
        config.model = "qwen-model"
        config.claude.provider = ProviderSpec(
            base_url="http://qwen.example:8000/v1", auth_token_env="QWEN_KEY"
        )
        if sealed:
            config.sandbox = parse_sandbox(
                {
                    "sandbox": {
                        "egress": {"allow": ["qwen.example:8000"]},
                        "env": {"allow": [], "model_key": "QWEN_KEY"},
                        "run": {
                            "root": "/scratch/runs",
                            "size": "1G",
                            "after": "remove",
                        },
                    }
                }
            )
        return config

    return build


@pytest.fixture
def launch(tmp_path):
    """Write the profile like a start does; return its folder and config."""

    def run(config):
        targets = profile.materialize_hermes_tui_profile(
            config, state_dir=tmp_path / "state"
        )
        home = targets[0] / ".hermes"
        return SimpleNamespace(
            home=home, config=yaml.safe_load((home / "config.yaml").read_text())
        )

    return run


# --- sealed runs: nothing from the host -------------------------------------


def test_sealed_agent_gets_no_shared_skill(shared, agent, launch):
    # Arrange
    config = agent(sealed=True)
    # Act
    result = launch(config)
    # Assert
    assert not (result.home / SKILLS_DIR).exists()


def test_sealed_agent_is_not_told_of_shared_skills(shared, agent, launch):
    # Arrange
    config = agent(sealed=True)
    # Act
    result = launch(config)
    # Assert
    assert result.config["skills"]["external_dirs"] == ["scitex-skills"]


def test_sealed_agent_gets_no_shared_mcp_server(shared, agent, launch):
    # Arrange
    config = agent(sealed=True)
    # Act
    result = launch(config)
    # Assert
    assert "mcp_servers" not in result.config


def test_sealed_agent_gets_nothing_from_the_project_folder(tmp_path, agent):
    # Arrange
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    make_layer(repo / ".scitex" / "agent-container" / ".agents")
    config = agent(sealed=True, workdir=repo)
    # Act
    layer = neutral_layer_for(config)
    # Assert
    assert (layer.skills, layer.mcp_servers) == ({}, {})


def test_broken_shared_folder_does_not_concern_a_sealed_agent(shared, agent):
    # Arrange
    (shared / "mcp.yaml").write_text("servers: [")
    config = agent(sealed=True)
    # Act
    layer = neutral_layer_for(config)
    # Assert
    assert layer.mcp_servers == {}


# --- normal agents ----------------------------------------------------------


def test_agent_gets_a_real_copy_of_a_shared_skill(shared, agent, launch):
    # Arrange
    config = agent()
    # Act
    result = launch(config)
    copied = result.home / SKILLS_DIR / "alpha"
    # Assert
    assert (copied / "SKILL.md").is_file() and not copied.is_symlink()


def test_shared_skills_are_registered_after_the_installed_ones(shared, agent, launch):
    # Arrange
    config = agent()
    # Act
    result = launch(config)
    # Assert
    assert result.config["skills"]["external_dirs"] == ["scitex-skills", SKILLS_DIR]


def test_agent_gets_the_shared_mcp_servers(shared, agent, launch):
    # Arrange
    config = agent()
    # Act
    servers = launch(config).config["mcp_servers"]
    # Assert
    assert set(servers) == {"tools", "web"}


def test_shared_servers_are_loaded_at_start(shared, agent, launch):
    # Arrange
    config = agent()
    # Act
    toolsets = launch(config).config["toolsets"]
    # Assert
    assert {"mcp-tools", "mcp-web"} <= set(toolsets)


def test_shared_token_stays_a_reference_in_the_profile(shared, agent, launch):
    # Arrange
    config = agent()
    # Act
    text = (launch(config).home / "config.yaml").read_text()
    # Assert
    assert "${SHARED_TOKEN}" in text and "tok-SECRET" not in text


def test_headless_profile_gets_the_shared_servers_too(shared, agent, tmp_path):
    # Arrange
    config = agent()
    # Act
    _, targets = profile.materialize_hermes_profile(
        config, state_dir=tmp_path / "state", api_port=18999
    )
    rendered = yaml.safe_load((targets[0] / ".hermes" / "config.yaml").read_text())
    # Assert
    assert "tools" in rendered["mcp_servers"]


def test_without_a_shared_folder_the_profile_is_unchanged(env, agent, launch, tmp_path):
    # Arrange
    env("SAC_AGENTS_DIR", str(tmp_path / "absent"))
    config = agent(mcp={"own": {"command": "own", "alwaysLoad": True}})
    # Act
    result = launch(config)
    # Assert
    assert (
        result.config["skills"]["external_dirs"],
        result.config["mcp_servers"],
        (result.home / SKILLS_DIR).exists(),
    ) == (["scitex-skills"], {"own": {"command": "own", "env": {}}}, False)


# --- the agent's own .mcp.json wins, null removes ---------------------------


def test_agent_value_wins_and_the_rest_of_the_server_stays(shared, agent, launch):
    # Arrange
    config = agent(mcp={"tools": {"command": "own"}})
    # Act
    server = launch(config).config["mcp_servers"]["tools"]
    # Assert
    assert (server["command"], server["args"]) == ("own", ["serve"])


def test_agent_null_removes_a_shared_server(shared, agent, launch):
    # Arrange
    config = agent(mcp={"tools": None})
    # Act
    servers = launch(config).config["mcp_servers"]
    # Assert
    assert set(servers) == {"web"}


def test_agent_null_removes_a_key_of_a_shared_server(shared, agent, launch):
    # Arrange
    config = agent(mcp={"tools": {"env": {"TOKEN": None}}})
    # Act
    server = launch(config).config["mcp_servers"]["tools"]
    # Assert
    assert server["env"] == {"KEEP": "1"}


def test_agent_can_switch_a_shared_server_off_by_always_load(shared, agent, launch):
    # Arrange
    config = agent(mcp={"tools": {"alwaysLoad": False}})
    # Act
    servers = launch(config).config["mcp_servers"]
    # Assert
    assert "tools" not in servers


def test_spec_mcp_server_replaces_the_whole_shared_entry(shared, agent, launch):
    # Arrange
    config = agent(mcp_servers={"tools": {"command": "spec", "alwaysLoad": True}})
    # Act
    server = launch(config).config["mcp_servers"]["tools"]
    # Assert
    assert server == {"command": "spec", "env": {}}


# --- which skills are copied ------------------------------------------------


def _profile_with_installed(tmp_path, *names):
    home = tmp_path / "profile"
    for name in names:
        (home / "scitex-skills" / name).mkdir(parents=True)
    return home


def _skill(directory, name):
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\n")


def _copied(home):
    root = home / SKILLS_DIR
    return {str(p.parent.relative_to(root)) for p in root.rglob("SKILL.md")}


NO_EXCLUDES = SimpleNamespace(exclude_skills=[])


def test_excluded_shared_skill_is_not_copied(shared, agent, launch):
    # Arrange
    config = agent(exclude_skills=["alph"])
    # Act
    result = launch(config)
    # Assert
    assert _copied(result.home) == {"beta"}


def test_nested_skill_is_excluded_by_its_declared_name(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "u", skills=("mine",))
    _skill(root / "skills" / "mine" / "05_testing", "mine-testing")
    home = tmp_path / "profile"
    config = SimpleNamespace(exclude_skills=["mine-testing"])
    # Act
    materialize_neutral_skills(config, load_layer(root), [home])
    # Assert
    assert _copied(home) == {"mine"}


@pytest.mark.parametrize(
    ("folder", "declared"),
    [
        ("govproc-private", "govproc-private"),
        ("govproc", "govproc-private"),
        ("mine/private", "secret-page"),
        ("mine/billing-private", "billing"),
    ],
)
def test_private_skill_is_never_copied(tmp_path, folder, declared):
    # Arrange
    root = make_layer(tmp_path / "shared", skills=("mine",))
    _skill(root / "skills" / folder, declared)
    home = tmp_path / "home"
    # Act
    materialize_neutral_skills(SimpleNamespace(), load_layer(root), [home])
    # Assert
    assert not (home / SKILLS_DIR / folder).exists()


def test_folder_of_private_notes_is_never_copied(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "shared", skills=("mine",))
    notes = root / "skills" / "mine" / "private"
    notes.mkdir()
    (notes / "hosts.md").write_text("internal\n")
    home = tmp_path / "home"
    # Act
    materialize_neutral_skills(SimpleNamespace(), load_layer(root), [home])
    # Assert
    assert not (home / SKILLS_DIR / "mine" / "private").exists()


def test_external_skill_is_not_copied(tmp_path):
    # Arrange
    root = make_layer(
        tmp_path / "u",
        skills=("alpha", "scitex"),
        settings={"external_skills": ["scitex"]},
    )
    home = tmp_path / "profile"
    # Act
    materialize_neutral_skills(NO_EXCLUDES, load_layer(root), [home])
    # Assert
    assert _copied(home) == {"alpha"}


def test_nested_copy_of_an_installed_skill_is_left_out(tmp_path):
    """Hermes refuses to load a skill whose name exists twice."""
    # Arrange
    root = make_layer(tmp_path / "u", skills=("scitex",))
    _skill(root / "skills" / "scitex" / "scientific", "scientific")
    home = _profile_with_installed(tmp_path, "scientific")
    # Act
    materialize_neutral_skills(NO_EXCLUDES, load_layer(root), [home])
    # Assert
    assert _copied(home) == {"scitex"}


def test_skill_removed_from_the_shared_folder_disappears(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "u", skills=("alpha", "beta"))
    home = tmp_path / "profile"
    materialize_neutral_skills(NO_EXCLUDES, load_layer(root), [home])
    (root / "skills" / "beta" / "SKILL.md").unlink()
    (root / "skills" / "beta").rmdir()
    # Act
    materialize_neutral_skills(NO_EXCLUDES, load_layer(root), [home])
    # Assert
    assert _copied(home) == {"alpha"}


def test_last_skill_gone_removes_the_folder(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "u", skills=("alpha",))
    home = tmp_path / "profile"
    materialize_neutral_skills(NO_EXCLUDES, load_layer(root), [home])
    # Act
    materialize_neutral_skills(NO_EXCLUDES, load_layer(tmp_path / "absent"), [home])
    # Assert
    assert not (home / SKILLS_DIR).exists()


def test_folder_that_sac_did_not_make_is_not_replaced(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "u")
    home = tmp_path / "profile"
    (home / SKILLS_DIR).mkdir(parents=True)
    # Act
    projecting = pytest.raises(ValueError, match="unmanaged")
    # Assert
    with projecting:
        materialize_neutral_skills(NO_EXCLUDES, load_layer(root), [home])


def test_copied_folder_is_marked_as_ours(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "u")
    home = tmp_path / "profile"
    # Act
    materialize_neutral_skills(NO_EXCLUDES, load_layer(root), [home])
    # Assert
    assert (home / SKILLS_DIR / MARKER).is_file()


def test_broken_link_in_a_shared_skill_is_named(tmp_path):
    # Arrange
    root = make_layer(tmp_path / "u", skills=("alpha",))
    link = root / "skills" / "alpha" / "page.md"
    link.symlink_to(tmp_path / "gone.md")
    # Act
    projecting = pytest.raises(NeutralConfigError, match=str(link))
    # Assert
    with projecting:
        materialize_neutral_skills(
            NO_EXCLUDES, load_layer(root), [tmp_path / "profile"]
        )


# --- layers and errors ------------------------------------------------------


def test_project_skill_wins_over_the_user_skill(shared, tmp_path):
    # Arrange
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    project = make_layer(repo / ".scitex" / "agent-container" / ".agents")
    config = SimpleNamespace(workdir=str(repo))
    # Act
    layer = neutral_layer_for(config)
    # Assert
    assert layer.skills["alpha"] == project / "skills" / "alpha"


def test_agent_without_a_workdir_gets_the_user_layer(shared):
    # Arrange
    config = SimpleNamespace(workdir=None)
    # Act
    layer = neutral_layer_for(config)
    # Assert
    assert layer.skills["alpha"] == shared / "skills" / "alpha"


def test_broken_shared_file_stops_the_start_and_is_named(shared, agent, launch):
    # Arrange
    (shared / "mcp.yaml").write_text("servers: {tools: tok-SECRET}")
    config = agent()
    # Act
    starting = pytest.raises(NeutralConfigError, match=str(shared / "mcp.yaml"))
    # Assert
    with starting:
        launch(config)
