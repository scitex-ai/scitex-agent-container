"""Claude Code hook-event handler subcommand.

Receives a Claude Code hook payload on stdin (JSON) and appends it to
the per-agent event ring-buffer via :mod:`event_log`. Intended to be
wired in the agent's ``.claude/settings.local.json``::

    "hooks": {
      "PreToolUse":        [{"matcher": "", "hooks": [
        {"type": "command", "command": "sac event ingest pretool"}
      ]}],
      "PostToolUse":       [...sac event ingest posttool],
      "UserPromptSubmit":  [...sac event ingest prompt],
      "Stop":              [...sac event ingest stop]
    }

The agent name is resolved in this order:

  1. ``--agent`` CLI flag
  2. ``SCITEX_AGENT_CONTAINER_AGENT`` env var
  3. ``CLAUDE_AGENT_ID`` env var
  4. basename of the current working directory

The hook command itself does not come here: ``event ingest KIND`` without a flag
is answered by ``_scitex_agent_container_bootstrap`` before the CLI is loaded.
Both ways store the event through :func:`event_log.ingest_stdin`.

The handler **never** fails loudly: any error is swallowed so that a
broken event log cannot block the agent's tool call.
"""

from __future__ import annotations

import click

from .._state.event_log import ingest_stdin
from .._state.event_log import resolve_agent as _resolve_agent  # noqa: F401


@click.command("ingest-hook-event")
@click.argument(
    "kind",
    type=click.Choice(
        ["pretool", "posttool", "prompt", "stop", "other"],
        case_sensitive=False,
    ),
)
@click.option(
    "--agent",
    "agent_flag",
    default="",
    help="Override the resolved agent name.",
)
def hook_event(kind: str, agent_flag: str) -> None:
    """Append a Claude Code hook event to the per-agent ring-buffer.

    \b
    Example:
      $ echo '{"tool":"Read"}' | sac event ingest pretool --agent example-agent
      $ echo '{}' | sac event ingest stop --agent example-agent
    """
    ingest_stdin(kind, agent_flag)
    # Returning cleanly is required — Claude Code treats non-zero exit
    # as a hook failure, which aborts the tool use for PreToolUse.
    return
