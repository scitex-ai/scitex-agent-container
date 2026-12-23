"""``sac agents convert-history``: move a conversation to another harness."""

from __future__ import annotations

from pathlib import Path

import click


@click.command(name="convert-history")
@click.argument(
    "session", type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.option(
    "--to", "target", required=True, type=click.Choice(["claude", "codex"])
)
@click.option(
    "--out",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="~/.claude/projects for Claude Code, a CODEX_HOME for Codex.",
)
@click.option(
    "--converter",
    type=click.Path(dir_okay=False, path_type=Path),
    help="The txcript program (default: ~/.scitex/agent-container/bin/txcript).",
)
@click.option(
    "--dry-run", is_flag=True, help="Show what would be kept; write nothing."
)
@click.option("--yes", "-y", is_flag=True, help="Do not ask before writing.")
def convert_history_cmd(
    session: Path,
    target: str,
    out: Path,
    converter: Path | None,
    dry_run: bool,
    yes: bool,
) -> None:
    """Write SESSION as a session of the other harness.

    SESSION is a session file of Claude Code or Codex. It is only read, so it
    may belong to a running agent. The copy keeps the session id. Name that id
    in the new agent's spec to continue the conversation there.

    The copy is shortened: from Claude Code, everything since the last
    compaction; from Codex, all messages and the newest tool calls. An existing
    session is never replaced.

    \b
    Example:
      $ sac agents convert-history rollout-ID.jsonl --to claude --out ~/.claude/projects --dry-run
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
            click.confirm(f"Write a {target} session under {out}?", abort=True)
        done = convert_history(session, target, out, converter=converter)
    except (HistoryError, OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{done.source} -> {target}: {done.summary}")
    click.echo(f"wrote: {done.path}")
    click.echo(f"session id: {done.session_id}")


def register(agent_group: click.Group) -> None:
    agent_group.add_command(convert_history_cmd)


__all__ = ["convert_history_cmd", "register"]
