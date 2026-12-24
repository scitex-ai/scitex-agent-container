"""`sac dev skills` — list / get / install agent-facing skills bundled with this package.

Self-contained. No scitex-dev runtime dep — walks the package's own
`_skills/scitex-agent-container/` directory directly.
"""

from __future__ import annotations

import os as _os
from pathlib import Path

import click

from ._helpers import HelpRecursiveGroup

PKG = "scitex-agent-container"


def _skills_root() -> Path:
    """Resolve the bundled `_skills/scitex-agent-container/` directory."""
    import scitex_agent_container

    pkg_dir = Path(scitex_agent_container.__file__).parent
    return pkg_dir / "_skills" / PKG


def _write_ownership_manifest(src: Path, target: Path) -> None:
    """Mark ``target`` as a copy that sac made and may replace."""
    from scitex_dev.skill_registry import (
        MANIFEST_NAME,
        SkillRecord,
        hash_skill_tree,
        projection_manifest_json,
    )

    record = SkillRecord(PKG, PKG, src, src / "SKILL.md", hash_skill_tree(src))
    (target / MANIFEST_NAME).write_text(
        projection_manifest_json([record], PKG), encoding="utf-8"
    )


def _refuse_foreign_target(target: Path) -> None:
    """Stop when ``target`` holds files that sac did not write.

    A symlink holds no files, and a copy carries the manifest.
    """
    from scitex_dev.skill_registry import MANIFEST_NAME

    if target.is_symlink() or not target.exists():
        return
    if (target / MANIFEST_NAME).is_file():
        return
    raise click.ClickException(
        f"{target} exists and was not made by sac (it has no {MANIFEST_NAME}). "
        "Nothing was changed. Move it away or choose another --dest, "
        "then run the command again."
    )


def _list_skill_files(root: Path) -> list[Path]:
    """All `.md` files under `_skills/scitex-agent-container/` (recursive)."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*.md") if p.is_file())


@click.group(name="skills", cls=HelpRecursiveGroup)
def skills_group() -> None:
    """Agent-facing skills bundled with scitex-agent-container.

    \b
    Examples:
      $ sac dev skills list
      $ sac dev skills get 01_installation
      $ sac dev skills install                      # → ~/.scitex/dev/skills/scitex-agent-container/ + Hermes exposure
      $ sac dev skills install --no-hermes-symlink  # store only, skip Hermes exposure
      $ sac dev skills install --claude-symlink     # (legacy) also expose to ~/.claude/skills/scitex/
    """


@skills_group.command(name="list")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON.")
def skills_list(as_json: bool) -> None:
    """List skill files bundled with this package.

    \b
    Example:
      $ sac dev skills list
      $ sac dev skills list --json
    """
    root = _skills_root()
    files = _list_skill_files(root)
    if as_json:
        import json as _json

        click.echo(
            _json.dumps(
                [{"name": p.stem, "path": str(p)} for p in files],
                indent=2,
            )
        )
        return
    if not files:
        click.echo(f"no skills found at {root}", err=True)
        raise SystemExit(1)
    for p in files:
        rel = p.relative_to(root)
        click.echo(f"{p.stem:36s}  {rel}")


@skills_group.command(name="get")
@click.argument("name")
@click.option("--json", "as_json", is_flag=True, help="Emit machine-readable JSON.")
def skills_get(name: str, as_json: bool) -> None:
    """Print the contents of a skill file by NAME (e.g. `01_installation`).

    \b
    Example:
      $ sac dev skills get 01_installation
      $ sac dev skills get 02_quick-start --json
    """
    root = _skills_root()
    target_stem = name[:-3] if name.endswith(".md") else name
    match = next((p for p in _list_skill_files(root) if p.stem == target_stem), None)
    if match is None:
        click.echo(f"skill not found: {name}", err=True)
        available = ", ".join(p.stem for p in _list_skill_files(root)[:8])
        click.echo(f"available: {available}…", err=True)
        raise SystemExit(1)
    if as_json:
        import json as _json

        click.echo(
            _json.dumps(
                {
                    "name": match.stem,
                    "path": str(match),
                    "content": match.read_text(encoding="utf-8"),
                },
                indent=2,
            )
        )
        return
    click.echo(match.read_text(encoding="utf-8"))


@skills_group.command(name="install")
@click.option(
    "--dest",
    type=click.Path(),
    default=None,
    help="Destination dir (default: ~/.scitex/dev/skills/scitex-agent-container/).",
)
@click.option(
    "--no-link",
    "no_link",
    is_flag=True,
    help="Copy files instead of symlinking. Default is symlink.",
)
@click.option(
    "--claude-symlink",
    is_flag=True,
    help="(Legacy opt-in) also expose at ~/.claude/skills/scitex/ for Claude Code consumers.",
)
@click.option(
    "--no-hermes-symlink",
    "no_hermes_symlink",
    is_flag=True,
    help="Skip the default Hermes exposure at ~/.hermes/skills/scitex-agent-container/.",
)
@click.option("--dry-run", is_flag=True, help="Preview without copying/linking.")
@click.option("--yes", "-y", is_flag=True, help="Skip confirmation prompt.")
def skills_install(
    dest: str | None,
    no_link: bool,
    claude_symlink: bool,
    no_hermes_symlink: bool,
    dry_run: bool,
    yes: bool,
) -> None:
    """Install this package's skills into a target directory.

    \b
    Default: symlink the entire `_skills/scitex-agent-container/` dir to
    ~/.scitex/dev/skills/scitex-agent-container/ (the canonical store,
    shared with `scitex-dev dev skills install`, resolved via $SCITEX_DIR)
    so add/rename/delete in source propagates immediately — then expose
    the installed package to Hermes (the first-option harness) at
    ~/.hermes/skills/scitex-agent-container/.

    Use --no-hermes-symlink to skip the Hermes exposure, and
    --claude-symlink (legacy opt-in) to also expose at
    ~/.claude/skills/scitex/ for Claude Code's skill loader.

    \b
    Example:
      $ sac dev skills install
      $ sac dev skills install --no-hermes-symlink
      $ sac dev skills install --claude-symlink     # legacy Claude Code exposure
      $ sac dev skills install --no-link --dest /tmp/sac-skills
    """
    del yes  # accepted for §2 compliance; install is non-interactive
    src = _skills_root().resolve()
    if not src.is_dir():
        click.echo(f"no skills directory at {src}", err=True)
        raise SystemExit(1)

    base = (
        Path(dest).expanduser() if dest else Path.home() / ".scitex" / "dev" / "skills"
    )
    target = base / PKG
    _refuse_foreign_target(target)

    if dry_run:
        action = "copy" if no_link else "symlink"
        click.echo(f"would {action} {src} → {target}")
        if not no_hermes_symlink:
            hermes_link = Path.home() / ".hermes" / "skills" / PKG
            click.echo(f"would symlink {hermes_link} → {target}")
        if claude_symlink:
            link = Path.home() / ".claude" / "skills" / "scitex"
            click.echo(f"would symlink {link} → {base}")
        return

    base.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        target.unlink()
    elif target.is_dir():
        import shutil as _shutil

        _shutil.rmtree(target)

    if no_link:
        import shutil as _shutil

        _shutil.copytree(src, target)
        _write_ownership_manifest(src, target)
        click.echo(f"copied {src} → {target}")
    else:
        _os.symlink(src, target, target_is_directory=True)
        click.echo(f"linked {target} → {src}")

    if not no_hermes_symlink:
        hermes_link = Path.home() / ".hermes" / "skills" / PKG
        hermes_link.parent.mkdir(parents=True, exist_ok=True)
        if hermes_link.is_symlink():
            hermes_link.unlink()
        if not hermes_link.exists():
            _os.symlink(target.resolve(), hermes_link, target_is_directory=True)
            click.echo(f"linked {hermes_link} → {target}")
        else:
            click.echo(
                f"warning: {hermes_link} exists and is not a symlink — skipping",
                err=True,
            )

    if claude_symlink:
        link = Path.home() / ".claude" / "skills" / "scitex"
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.is_symlink():
            link.unlink()
        if not link.exists():
            _os.symlink(base.resolve(), link, target_is_directory=True)
            click.echo(f"linked {link} → {base}")
        else:
            click.echo(
                f"warning: {link} exists and is not a symlink — skipping",
                err=True,
            )
