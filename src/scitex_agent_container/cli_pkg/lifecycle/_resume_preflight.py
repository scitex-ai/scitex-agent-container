"""Operator-facing ``--resume <uuid>`` preflight (#192, Part B #3).

When the operator EXPLICITLY asks ``sac agents start <name> --resume
<uuid>`` and that uuid does not exist in the agent's Claude Code projects
store, the recovery must be INFORMATIVE and SELECTABLE — never a silent
fresh start (operator design 4488):

  * fail loud BEFORE launching the runner,
  * list the conversations that ARE resumable for this agent (with
    timestamps + first-message snippets), and
  * point the operator at ``--resume <chosen>`` (an informed choice) or
    the EXPLICIT last-resort fresh start (``--session new-session``).

This is the synchronous, human-in-the-loop half of Part B #3. The
autonomous runner (which cannot prompt) keeps the documented last-resort
fresh start, but now surfaces the same candidate list loudly via
``session.jsonl`` (see ``_runners/_session_conversation.py``).

The conversations live inside the agent's container ``$HOME``, under
``.claude/projects/<encoded folder the agent runs in>/``. This module resolves
that store and lists the candidates. When the store can't be located (e.g. a remote agent
whose conversations live on another host), the preflight degrades to a
LOUD warning rather than a hard block — the runner-side candidate
surfacing then becomes the operator's window.
"""

from __future__ import annotations

import copy
from pathlib import Path

import click

from ...config import AgentConfig

__all__ = ["ResumePreflightError", "preflight_resume_id"]


class ResumePreflightError(click.ClickException):
    """Raised when an explicit ``--resume <uuid>`` names an unknown session.

    A ``click.ClickException`` so the CLI prints the (informative) message
    and exits non-zero without a traceback — the operator sees the
    candidate list and the next-step hint, then re-runs with a chosen id.
    """


def _container_homes(config: AgentConfig) -> list[Path]:
    """Existing host folders that can back the container ``$HOME``.

    The same list the launch uses to decide whether there is a conversation: a
    bind or an overlay in the spec first, then ``runtime/<name>/home``. Empty when
    none exists yet (the caller then degrades to a loud warning).
    """
    from ..._runtime_paths import runtime_base_dir
    from ...runtimes._apptainer_inner_argv_tui import _candidate_transcript_homes

    homes = _candidate_transcript_homes(config)
    homes.append(runtime_base_dir() / config.name / "home")
    return [home for home in dict.fromkeys(homes) if home.is_dir()]


def _start_cwd(config: AgentConfig) -> str:
    """The folder the start will open, which names the conversation store.

    For a git checkout that is the agent's own worktree, not ``spec.workdir``.
    ``config`` is not planned yet at this point, so plan a copy.
    """
    from ..._lifecycle._worktree_policy import WorktreePolicyError, plan_task_worktree

    planned = copy.copy(config)
    try:
        plan_task_worktree(planned, provision=False)
    except WorktreePolicyError:  # stx-allow: fallback (reason: the start itself refuses with this error right after; here only the folder name is needed)
        return str(Path(config.workdir).expanduser())
    return str(Path(planned.workdir).expanduser())


def preflight_resume_id(
    config: AgentConfig,
    resume_id: str,
    *,
    is_remote: bool = False,
    tail_lines: int | None = None,
) -> None:
    """Validate an explicit ``--resume`` id; fail loud + informative on miss.

    Looks up the agent's resumable conversations in its container projects
    store. If ``resume_id`` matches one, returns silently (the resume is a
    valid choice). If it does not match:

      * with discoverable candidates → raise :class:`ResumePreflightError`
        listing them + the ``--resume <chosen>`` / explicit-fresh-start
        next steps;
      * with NO candidates → raise naming that nothing is resumable
        (start fresh with ``--session new-session``).

    When the store can't be located (remote agent, or the container home
    hasn't been materialised yet) the check degrades to a LOUD stderr
    warning and returns — it does not hard-block, because the id may be
    valid on the remote side and the runner will surface candidates via
    ``sac agents tail``.

    ``is_remote`` lets the caller skip the local-store assertion for
    cross-host agents (their conversations are not on this host).

    ``tail_lines`` (CLI ``-n``/``--tail-lines``, ``sac-session-candidates-
    tail-preview``): how many TRAILING messages of each candidate's
    transcript to preview in the listing below — more identifying than
    the opening prompt when picking which conversation to resume. ``None``
    (the default) defers to :data:`_session_candidates.DEFAULT_TAIL_LINES`.
    """
    from ..._runners._session_candidates import (
        DEFAULT_TAIL_LINES,
        format_candidates,
        list_session_candidates,
    )

    effective_tail_lines = DEFAULT_TAIL_LINES if tail_lines is None else tail_lines

    if is_remote:
        click.echo(
            f"[--resume] agent {config.name!r} is remote; the resume id "
            f"{resume_id!r} cannot be verified locally. If it is stale the "
            f"runner will surface the resumable conversations via "
            f"`sac agents tail {config.name}`.",
            err=True,
        )
        return

    homes = _container_homes(config)
    if not homes:
        click.echo(
            f"[--resume] could not locate the conversation store for "
            f"{config.name!r} (container home not materialised yet); the "
            f"resume id {resume_id!r} cannot be verified before launch. "
            f"If it is stale the runner will surface candidates via "
            f"`sac agents tail {config.name}`.",
            err=True,
        )
        return

    workdir = _start_cwd(config)
    candidates = [
        candidate
        for home in homes
        for candidate in list_session_candidates(
            workdir, home=home, tail_lines=effective_tail_lines
        )
    ]
    if any(c.session_id == resume_id for c in candidates):
        return  # valid choice — proceed to launch.

    listing = format_candidates(candidates)
    if candidates:
        raise ResumePreflightError(
            f"agent {config.name!r}: requested --resume {resume_id} but no "
            f"conversation with that id exists in the projects store.\n"
            f"Resumable conversations:\n{listing}\n"
            f"Re-run with `--resume <one-of-the-above>` to resume a specific "
            f"one, or `--session new-session` to start fresh explicitly."
        )
    raise ResumePreflightError(
        f"agent {config.name!r}: requested --resume {resume_id} but the "
        f"projects store holds no resumable conversations at all.\n{listing}\n"
        f"Start fresh explicitly with `--session new-session` (drop "
        f"--resume)."
    )
