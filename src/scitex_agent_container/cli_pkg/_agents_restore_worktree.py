"""Explicit identity-preserving recovery of one missing agent-owned checkout."""

from __future__ import annotations

import json

import click

from .._lifecycle._worktree_policy import WorktreePolicyError
from .._lifecycle._worktree_restore import restore_owned_task_worktree
from ..config import load_config
from ..config._resolve import resolve_with_prefix


def _require_owning_host(config) -> None:
    bound = config.hosts_spec.host
    if not bound:
        return
    from .._state.host_config import load as load_host_config
    from ..config._host import resolve_hostname
    from .lifecycle._common import _local_host_names
    from .lifecycle._host_chain import resolve_host_chain

    current = resolve_hostname()
    route = resolve_host_chain(
        bound, current, load_host_config().peers, local_names=_local_host_names(current)
    )
    if route.kind != "local":
        raise click.ClickException(
            f"restore must run on the declared owning host for {config.name}; "
            "invoke sac --on <owning-peer> agents restore-worktree there"
        )


@click.command(name="restore-worktree")
@click.argument("name")
@click.option(
    "--expected-tip", required=True, help="Exact retained full branch commit ID."
)
@click.option(
    "--apply",
    "--yes",
    "-y",
    "apply",
    is_flag=True,
    help="Apply the exact previously reviewed receipt.",
)
@click.option(
    "--dry-run", is_flag=True, help="Preview the restore receipt (the default)."
)
@click.option("--receipt-sha256", help="SHA256 emitted by the unchanged dry-run plan.")
def restore_worktree(
    name: str, expected_tip: str, apply: bool, dry_run: bool, receipt_sha256: str | None
) -> None:
    """Restore NAME's absent recorded checkout, or approve the one that is there.

    When a start refuses the folder because nothing proves that it is NAME's own,
    the receipt shows its branch, commit and open changes. Applying the receipt
    says that it is, and changes no file of the agent. Dry-run by default.

    Preserve its primary checkout, ownership record, existing branch and
    history. This operation never starts or replaces an agent. General Git
    command policy remains unchanged. Output is a reviewable JSON receipt.
    Replace FULL_COMMIT_SHA with the exact retained branch tip. Applying the
    plan additionally requires --yes (alias --apply) and its unchanged
    --receipt-sha256. Explicit --dry-run cannot be combined with approval.

    \b
    Example (preview only; use the exact canonical agent name):
      $ sac agents restore-worktree worker-agent --expected-tip FULL_COMMIT_SHA --dry-run
    """
    if apply and dry_run:
        raise click.UsageError("--dry-run cannot be combined with --apply/--yes/-y")
    if apply and not receipt_sha256:
        raise click.ClickException(
            "--apply requires the exact dry-run --receipt-sha256"
        )
    try:
        config = load_config(resolve_with_prefix(name))
        if config.name != name:
            raise click.ClickException(
                "restore requires the exact canonical agent name"
            )
        _require_owning_host(config)
        receipt = restore_owned_task_worktree(
            config,
            expected_tip=expected_tip,
            apply=apply,
            receipt_sha256=receipt_sha256,
        )
    except (WorktreePolicyError, OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(receipt, indent=2, sort_keys=True))


def register(agent_group: click.Group) -> None:
    agent_group.add_command(restore_worktree)


__all__ = ["register", "restore_worktree"]
