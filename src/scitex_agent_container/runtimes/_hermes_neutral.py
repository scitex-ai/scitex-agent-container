"""Give Hermes profiles the harness-neutral agent layer (ADR-0033).

* skills: copied (a link to the host dangles inside a container) into
  ``<profile>/neutral-skills`` and registered in ``skills.external_dirs``.
* MCP servers: the lowest layer under the agent's own ``.mcp.json``, merged by
  the rules of :mod:`._mcp_merge` (the agent wins per key, ``null`` removes).

A private skill (its folder or its declared name is ``private`` or ends in
``-private``) is never copied: a Hermes agent may run on any engine, also one that
must not see internal pages. Such an agent gets it through its own files.

``AGENTS.md`` and hooks are not projected: each agent has its own role prompt,
and hook scripts are written for Claude's tool names and payloads.

A sealed run (``spec.sandbox``) gets nothing from here: the layer is host state.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from .._neutral_config import (
    Layer,
    NeutralConfigError,
    find_project_root,
    load_layer,
    merge_layers,
    project_layer_root,
    user_layer_root,
)
from .._neutral_config._claude import render_mcp
from ._hermes_skills import INSTALLED_SKILLS_DIR, swap_projection
from ._mcp_merge import merge_mcp_json

SKILLS_DIR = "neutral-skills"
MARKER = ".sac-neutral-skills"

_JUNK = shutil.ignore_patterns("__pycache__", ".git", "*.log")
_NAME_RE = re.compile(r"^name:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", re.MULTILINE)


def neutral_layer_for(config: Any) -> Layer:
    """The user layer with the workdir's project layer on top."""
    root = user_layer_root()
    if getattr(config, "sandbox", None) is not None:
        # Sealed run: not even read, so host state cannot reach or stop it.
        return Layer(root=root)
    user = load_layer(root)
    workdir = str(getattr(config, "workdir", None) or "").strip()
    project = find_project_root(Path(workdir).expanduser()) if workdir else None
    if project is None:
        return user
    return merge_layers(user, load_layer(project_layer_root(project)))


# --- skills -----------------------------------------------------------------


def _skill_names(directory: Path) -> set[str]:
    """The names Hermes finds a skill by; empty when it is not a skill."""
    page = directory / "SKILL.md"
    if not page.is_file():
        return set()
    declared = _NAME_RE.search(page.read_text(encoding="utf-8", errors="replace"))
    return {directory.name, *(declared.groups() if declared else ())}


def _is_private(names: set[str]) -> bool:
    return any(name == "private" or name.endswith("-private") for name in names)


def _is_dropped(
    directory: Path, rel: Path, excluded: list[str], installed: set[str]
) -> bool:
    names = _skill_names(directory)
    if _is_private({directory.name, *names}):
        return True
    # Hermes refuses to load a name that exists twice; the package's copy wins.
    return bool(names & installed) or any(
        pattern in text for pattern in excluded for text in (str(rel), *names)
    )


def _copy_skill(
    name: str, source: Path, target: Path, excluded: list[str], installed: set[str]
) -> None:
    def ignore(directory: str, entries: list[str]) -> set[str]:
        here = Path(directory)
        rel = Path(name) / here.relative_to(source)
        return set(_JUNK(directory, entries)) | {
            entry
            for entry in entries
            if (here / entry).is_dir()
            and _is_dropped(here / entry, rel / entry, excluded, installed)
        }

    try:
        shutil.copytree(source, target, symlinks=False, ignore=ignore)
    except shutil.Error as exc:
        failed, _, reason = exc.args[0][0]
        raise NeutralConfigError(
            f"{failed}: shared skill '{name}' cannot be copied ({reason})"
        ) from exc
    except OSError as exc:
        raise NeutralConfigError(
            f"{exc.filename or source}: shared skill '{name}' cannot be copied "
            f"({exc.strerror})"
        ) from exc


def materialize_neutral_skills(
    config: Any, layer: Layer, profiles: list[Path]
) -> list[str]:
    """Copy the layer's skills into each profile; return its external_dirs entry.

    Runs after :func:`._hermes_skills.materialize_installed_skills`, whose
    copies win over a shared skill of the same name.
    """
    external = set(layer.settings.get("external_skills") or [])
    excluded = [p for p in (getattr(config, "exclude_skills", None) or []) if p]
    projected = False
    for profile in profiles:
        profile.mkdir(parents=True, exist_ok=True)
        target = profile / SKILLS_DIR
        if target.exists() and not (target / MARKER).is_file():
            raise ValueError(f"Refusing to replace unmanaged skill directory: {target}")
        packages = profile / INSTALLED_SKILLS_DIR
        installed = (
            {entry.name for entry in packages.iterdir() if entry.is_dir()}
            if packages.is_dir()
            else set()
        )
        skills = {
            name: path
            for name, path in layer.skills.items()
            if name not in external
            and not _is_dropped(path, Path(name), excluded, installed)
        }
        if not skills:
            if target.exists():
                shutil.rmtree(target)
            continue
        with tempfile.TemporaryDirectory(
            prefix=".neutral-skills-", dir=profile
        ) as scratch:
            staging = Path(scratch) / "projection"
            staging.mkdir()
            for name, path in skills.items():
                _copy_skill(name, path, staging / name, excluded, installed)
            (staging / MARKER).write_text("managed by sac (ADR-0033)\n")
            swap_projection(staging, target, Path(scratch) / "previous")
        projected = True
    # Relative to HERMES_HOME, like the installed-package projection.
    return [SKILLS_DIR] if projected else []


# --- MCP servers ------------------------------------------------------------


def neutral_mcp_baseline(config: Any, layer: Layer) -> dict[str, dict[str, Any]]:
    """The shared servers that go UNDER the agent's materialized ``.mcp.json``.

    ``to_home`` has already dropped the ``null`` entries from that file, so the
    agent's layers are applied here once more to honour what they remove.
    ``${VAR}`` stays a reference: Hermes resolves it from the agent's own env.
    """
    if not layer.mcp_servers:
        return {}
    from ._to_home_deployers import _read_and_interpolate
    from ._to_home_resolve import materialization_layer_dirs

    # A shared server is there to be used, so it is loaded at start.
    doc = {
        "mcpServers": {
            name: {**entry, "alwaysLoad": True}
            for name, entry in render_mcp(layer.mcp_servers)["mcpServers"].items()
        }
    }
    for _, directory in materialization_layer_dirs(config):
        source = directory / ".mcp.json" if directory is not None else None
        if source is None or not source.is_file():
            continue
        text = _read_and_interpolate(source, config)
        try:
            overlay = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError as exc:
            raise ValueError(f"{source}: not valid JSON ({exc})") from None
        doc = merge_mcp_json(doc, overlay)
    # spec.mcp_servers replaces a whole entry (mcp_config), so nothing shared
    # may shine through it.
    own = set(getattr(config, "mcp_servers", None) or {})
    return {
        name: entry
        for name, entry in doc["mcpServers"].items()
        if name in layer.mcp_servers and name not in own
    }


__all__ = [
    "MARKER",
    "SKILLS_DIR",
    "materialize_neutral_skills",
    "neutral_layer_for",
    "neutral_mcp_baseline",
]
