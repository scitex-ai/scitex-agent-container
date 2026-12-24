"""`sac dev skills` — list / get / install agent-facing skills bundled with this package.

`list` and `get` walk the package's own `_skills/scitex-agent-container/`
directory directly. `install` uses scitex-dev's skills layout
(`~/.scitex/skills/<pkg>/public/`).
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


def _layout_skill_dir() -> Path:
    """This package's skill directory in scitex-dev's layout.

    ``<scitex-dir>/skills/<pkg>/public/<skill>/``, where ``<pkg>`` drops the
    ``scitex-`` prefix of the distribution name.
    """
    base = Path(_os.environ.get("SCITEX_DIR") or Path.home() / ".scitex")
    return base / "skills" / PKG.removeprefix("scitex-") / "public" / PKG


def _expose_hermes(target: Path, dry_run: bool) -> None:
    """Symlink ~/.hermes/skills/<PKG> to ``target`` (an installed skill dir)."""
    hermes_link = Path.home() / ".hermes" / "skills" / PKG
    if dry_run:
        click.echo(f"would symlink {hermes_link} → {target}")
        return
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
      $ sac dev skills install                      # → ~/.scitex/skills/agent-container/public/ + Hermes exposure
      $ sac dev skills install --no-hermes-symlink  # layout only, skip Hermes exposure
      $ sac dev skills install --dest /tmp/s        # flat symlink into /tmp/s/scitex-agent-container/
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
    from ._helpers._skill_pages import find_page

    root = _skills_root()
    target_stem = name[:-3] if name.endswith(".md") else name
    match = find_page(target_stem, _list_skill_files(root))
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
    help="Flat destination dir instead of the default "
    "~/.scitex/skills/agent-container/public/ layout.",
)
@click.option(
    "--no-link",
    "no_link",
    is_flag=True,
    help="Always copy the files, never symlink them.",
)
@click.option(
    "--claude-symlink",
    is_flag=True,
    help="With --dest (legacy opt-in): also expose DEST at ~/.claude/skills/scitex/. "
    "The default install already links each skill into ~/.claude/skills/.",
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
    """Install this package's skills.

    \b
    Default: scitex-dev's layout install into
    ~/.scitex/skills/agent-container/public/scitex-agent-container/. It
    links each skill into ~/.agents/skills/ (Codex reads that folder),
    links ~/.claude/skills/ to that, and removes its old links in
    ~/.codex/skills/. Then the skill is exposed to Hermes (the
    first-option harness) at ~/.hermes/skills/scitex-agent-container/.
    --dest symlinks (or copies) `_skills/scitex-agent-container/` into
    DEST instead.

    Use --no-hermes-symlink to skip the Hermes exposure, and, with --dest,
    --claude-symlink (legacy opt-in) to also expose DEST at
    ~/.claude/skills/scitex/.

    \b
    Example:
      $ sac dev skills install
      $ sac dev skills install --no-hermes-symlink
      $ sac dev skills install --dry-run
      $ sac dev skills install --no-link --dest /tmp/sac-skills
    """
    del yes  # accepted for §2 compliance; install is non-interactive
    src = _skills_root().resolve()
    if not src.is_dir():
        click.echo(f"no skills directory at {src}", err=True)
        raise SystemExit(1)

    if not dest:
        from scitex_dev.cli import install_package_skills

        code = install_package_skills(PKG, no_link=no_link, dry_run=dry_run)
        if code == 0 and not no_hermes_symlink:
            _expose_hermes(_layout_skill_dir(), dry_run)
        raise SystemExit(code)

    base = Path(dest).expanduser()
    target = base / PKG
    _refuse_foreign_target(target)

    if dry_run:
        action = "copy" if no_link else "symlink"
        click.echo(f"would {action} {src} → {target}")
        if not no_hermes_symlink:
            _expose_hermes(target, dry_run)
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
        _expose_hermes(target, dry_run)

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
