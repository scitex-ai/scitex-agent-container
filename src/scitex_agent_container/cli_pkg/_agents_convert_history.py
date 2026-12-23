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
    compaction; from Codex, all messages and the newest tool calls. An existing
    session is never replaced.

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


def register(agent_group: click.Group) -> None:
    agent_group.add_command(convert_history_cmd)


__all__ = ["convert_history_cmd", "register"]
