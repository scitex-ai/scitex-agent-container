"""``sac agents convert-history``: move a conversation to another harness."""

from __future__ import annotations

from pathlib import Path

import click


@click.command(name="convert-history")
@click.argument("session", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--to", "target", required=True, type=click.Choice(["claude", "codex"]))
@click.option(
    "--out",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="~/.claude/projects for Claude Code, $CODEX_HOME/sessions for Codex.",
)
@click.option(
    "--workdir",
    type=click.Path(file_okay=False, path_type=Path),
    help="For Claude Code: the folder the new agent works in, when it is not the "
    "old one. With a git worktree this is the worktree.",
)
@click.option(
    "--converter",
    type=click.Path(dir_okay=False, path_type=Path),
    help="The txcript program (default: ~/.scitex/agent-container/bin/txcript).",
)
@click.option("--dry-run", is_flag=True, help="Show what would be kept; write nothing.")
@click.option("--yes", "-y", is_flag=True, help="Write the session.")
def convert_history_cmd(
    session: Path,
    target: str,
    out: Path,
    workdir: Path | None,
    converter: Path | None,
    dry_run: bool,
    yes: bool,
) -> None:
    """Write SESSION as a session of the other harness.

    SESSION is a session file of Claude Code or Codex. It is only read, so it
    may belong to a running agent. The copy keeps the session id. Continue it
    with claude.resume_id in a Claude agent's spec, or for Codex with
    `sac agents start NAME --resume ID`.

    The copy is shortened: from Claude Code, everything since the last
    compaction; from Codex, all messages and the newest tool calls. Claude's
    thinking goes to Codex as text marked as a thought. An existing session is
    never replaced.

    \b
    Example:
      $ sac agents convert-history rollout-ID.jsonl --to claude --out ~/.claude/projects --yes
    """
    from .._history import HistoryError, convert_history, shorten_history

    try:
        if dry_run:
            short = shorten_history(session)
            click.echo(f"{short.source} -> {target}: {short.summary}")
            click.echo(f"session id: {short.session_id}")
            click.echo("dry run: nothing written")
            return
        if not yes:
            raise click.UsageError(
                f"refusing to write a {target} session under {out} without "
                "--yes/-y; --dry-run shows what would be kept"
            )
        done = convert_history(
            session, target, out, workdir=workdir, converter=converter
        )
    except (HistoryError, OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{done.source} -> {target}: {done.summary}")
    click.echo(f"wrote: {done.path}")
    click.echo(f"session id: {done.session_id}")


@click.command(name="install-converter")
@click.option("--dry-run", is_flag=True, help="Show what would be fetched.")
@click.option("--yes", "-y", is_flag=True, help="Fetch and install it.")
def install_converter_cmd(dry_run: bool, yes: bool) -> None:
    """Install txcript, the program that converts conversations.

    One release is pinned by checksum. It goes to
    ~/.scitex/agent-container/bin/txcript; a file that is already that release
    is kept.

    \b
    Example:
      $ sac agents install-converter --yes
    """
    from .._history import HistoryError, install_converter
    from .._history._convert import default_converter
    from .._history._install import ARCHIVE_URL

    if dry_run:
        click.echo(f"would fetch {ARCHIVE_URL}")
        click.echo(f"would write {default_converter()}")
        return
    if not yes:
        raise click.UsageError(
            "refusing to fetch and install a program without --yes/-y; "
            "--dry-run shows from where"
        )
    try:
        path = install_converter()
    except (HistoryError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"installed: {path}")


def register(agent_group: click.Group) -> None:
    agent_group.add_command(convert_history_cmd)
    agent_group.add_command(install_converter_cmd)


__all__ = ["convert_history_cmd", "install_converter_cmd", "register"]
