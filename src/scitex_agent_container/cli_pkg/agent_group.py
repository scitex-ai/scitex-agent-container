"""``sac agents`` noun-group — every agent-scoped operation.

Plural form. Renamed from ``sac agent`` so the verb shape lines up
with the list-of-things commands underneath (``start NAME...``,
``stop NAME...``, ``delete NAME...``, ``tail NAME...``).

``accounts`` lives at the top level (``sac accounts``); the credential
store is fleet-wide, not agent-scoped.
"""

from __future__ import annotations

import click

from ._agent_prune_claude import prune_claude as _prune_claude_impl
from ._agents_convert_history import register as _register_convert_history
from ._agents_restore_worktree import register as _register_restore_worktree
from ._create import create as _create_impl
from ._explain import explain as _explain_impl
from ._helpers import HelpRecursiveGroup
from ._whoami import whoami as _whoami_impl
from .agents_prune_claude import archive_claude_bloat as _archive_claude_bloat_impl
from .build_cmds import check as _check_impl
from .info_cmds import find as _find_impl
from .info_cmds import roles as _roles_impl
from .info_cmds import tail_session as _tail_impl
from .lifecycle import attach as _attach_impl
from .lifecycle import delete as _delete_impl
from .lifecycle import forget as _forget_impl
from .lifecycle import fork as _fork_impl
from .lifecycle import rename as _rename_impl
from .lifecycle import restart as _restart_impl
from .lifecycle import start as _start_impl
from .lifecycle import stop as _stop_impl
from .recall_cmds import recall as _recall_impl
from .send_cmds import send as _send_impl
from .status_cmds import health as _health_impl
from .status_cmds import status as _status_impl


def _rebind(
    cmd: click.Command,
    new_name: str,
    *,
    hidden: bool = False,
    deprecated: bool | str = False,
) -> click.Command:
    return click.Command(
        name=new_name,
        callback=cmd.callback,
        params=list(cmd.params),
        help=cmd.help,
        short_help=cmd.short_help,
        epilog=cmd.epilog,
        hidden=hidden,
        deprecated=deprecated,
    )


class _AgentsGroup(HelpRecursiveGroup):
    """Render ``sac agents --help`` with grouped sections instead of one
    flat alphabetical list."""

    COMMAND_CATEGORIES = [
        (
            "Lifecycle",
            [
                "create",
                "start",
                "fork",
                "stop",
                "restart",
                "reconcile",
                "restart-login-expired",
                "resume-rate-limited",
                "check-screens",
                "relocate",
                "reconcile-turn-bridge",
                "rename",
                "delete",
                "forget",
                "spawn-from-here",
            ],
        ),
        ("Interact", ["send", "attach", "send-from-folder"]),
        (
            "Inspect",
            [
                "list",
                "list-activity",
                "status",
                "health",
                "show-auth-status",
                "tail",
                "recall",
                "explain",
                "state",
                "validate-auth-verdicts",
                "validate-telegram",
            ],
        ),
        ("Preflight", ["check", "validate-wake"]),
        ("Discovery", ["find", "list-roles", "show-identity"]),
        (
            "Maintenance",
            [
                "prune-claude",
                "archive-claude-bloat",
                "refresh-acl",
                "declare-a2a-host",
                "migrate-layers",
                "migrate-engines",
                "migrate-images",
                "scratch-migrate",
                "link-specs",
                "restore-worktree",
                "convert-history",
                "install-converter",
                "provision-cards-notify",
                "receive-cards-store-credential",
                "sync-cards-store-credential",
            ],
        ),
    ]


@click.group(name="agents", cls=_AgentsGroup)
def agent_group() -> None:
    """Agent lifecycle, status, introspection, and snapshots."""


# Lifecycle verbs
# `create` scaffolds a fresh v3 spec.yaml + to_home/ skeleton (card
# sac-fresh-agent-specs, 2026-06-13). Placed FIRST in the lifecycle
# block — authoring precedes start/stop.
#
# This command was named `new` until card
# refactor/consolidate-create-into-new-templates: the OLD, narrower
# `sac agents create` (auto-detect / marker-block machinery, card
# sac-templated-agent-create 2026-06-25) was folded into `new`'s
# dir-template system, which freed the `create` name back up — `new`
# was then renamed to `create` for CRUD-consistent naming (the CLI
# already has `delete`). Use
# `sac agents create <name> --template python_developer|researcher|generalist
# --project <p>`.
# Keep _CreateCommand's raw-argument capture and live template help. Rebinding
# it as a plain click.Command would discard both overrides.
agent_group.add_command(_create_impl)
agent_group.add_command(_rebind(_start_impl, "start"))
# `fork` — spawn a context-inheriting child of a running agent (forks the
# parent's live session, then diverges; parent never stops). See the
# fork-spawning skill + docs/adr/0019. The verb is `fork`; the noun "twin" is
# retired (operator, 2026-09-19: a noun must not name a command).
agent_group.add_command(_rebind(_fork_impl, "fork"))
# `show-identity` — in-container self-orientation (operator, 2026-09-29: an
# agent must know its own identity — how it was born, where it is
# defined). Answers from injected env + resolvable spec.yaml.
agent_group.add_command(_rebind(_whoami_impl, "show-identity"))
agent_group.add_command(
    _rebind(
        _whoami_impl, "whoami", hidden=True, deprecated="Use sac agents show-identity."
    )
)
agent_group.add_command(_rebind(_stop_impl, "stop"))
agent_group.add_command(_rebind(_restart_impl, "restart"))
# `reconcile` — the ENFORCER of "should be running => is running", and the
# only thing that ever has been. `restart: {policy: on-failure}` in ~93
# specs was dead code: the loop that reads it (`_lifecycle.health
# .health_monitor`) is launched on a daemon thread by `agent_start` and dies
# with the short-lived `sac agents start` CLI that launched it, while the
# resident listen daemon only reconciles CARDS. So when an OAuth rotation
# killed 33 agents they stayed dead until the operator noticed by chance.
# Dry-run by default; only ever restarts a CORPSE (no tmux session => no
# context to lose), never a deliberately-stopped or live-but-wedged agent.
from ._agents_reconcile import register as _register_reconcile  # noqa: E402

_register_reconcile(agent_group)
# `restart-login-expired` — the SIBLING enforcer. `reconcile` restarts DEAD
# (no tmux session) agents; this restarts LIVE ones wedged behind a frozen
# "Login expired" banner, which reconcile explicitly leaves alone (touching a
# live session destroys context). Detection is READ-ONLY + 2-run-corroborated;
# the restart is rate-limited like reconcile and goes through the pool-loading
# start path so it cannot strip CCT/Telegram tokens. DEPLOY GATE: the scheduled
# `sac.restart-login-expired-agents` timer must NOT be enabled on a host until
# that host's auth-heal.py `scan_tui` cron is retired (double-supervisor risk).
from ._agents_restart_login_expired import (  # noqa: E402
    register as _register_restart_login_expired,
)

_register_restart_login_expired(agent_group)
# `resume-rate-limited` — the THIRD enforcer, and the shape the other two
# divide the fleet around without covering. `reconcile` owns corpses;
# `restart-login-expired` owns auth wedges; a provider rate wall is neither.
# The tmux session is alive (so reconcile hands off) and the banner is not an
# auth banner (so the auth matcher excludes it, saying "a restart does not fix
# a rate wall" — correct, and the corollary is that it does not need fixing,
# it needs waiting out). INCIDENT 2026-08-28: a session limit stopped agents
# at ~17:25 UTC, the limit lifted at 19:10 UTC, and nothing resumed until the
# operator asked at 20:56 UTC. This verb reads the reset the provider itself
# printed, HOLDS until it passes — so it structurally cannot hammer a live
# limit — and then CONTINUES the agent through the verified delivery path
# rather than restarting it, because the context survived the wall.
from ._agents_resume_rate_limited import (  # noqa: E402
    register as _register_resume_rate_limited,
)

_register_resume_rate_limited(agent_group)
# `check-screens`: sessions that stand still at a menu, also those that sac did
# not start. The three commands above see only agents of sac.
from ._agents_check_screens import register as _register_check_screens  # noqa: E402

_register_check_screens(agent_group)
# `send-from-folder`: a PROGRAM wakes an agent, also one in a plain tmux window that
# sac did not start and that has no `/v1/turn`. It is for a timer; what a person or an
# agent says to an agent goes through `send`, see below.
from ._agents_wake import register as _register_wake  # noqa: E402

_register_wake(agent_group)
# `auth-audit` — READ-ONLY comparison of the shipped auth verdict against the
# pane's LAYOUT. It exists because `auth-status` flags WORKING agents: a banner
# is the last thing an agent RENDERED, not proof it is broken now, so an agent
# that 401'd, recovered and went idle stays flagged forever (verified live
# 2026-07-18 on `grant`, whose capture is checked in as a regression fixture).
# The frozen-across-two-runs hardening makes it worse, because an idle pane is
# maximally frozen. This verb counts those false positives; it NEVER restarts
# anything.
#
# It does NOT gate the restarter. An earlier draft of this comment said no
# automated restarter ships until the false-positive count is zero fleet-wide;
# the operator overruled that on 2026-07-19 — restarting a healthy agent is
# cheap, and withholding the mechanism costs more than the occasional wasted
# restart. The defect worth fixing is the PERMANENT case, where one healthy
# agent is restarted every cycle forever because a historical banner never
# leaves the pane. A tail window fixes that; a gate on this count would not.
from ._agents_auth_audit import register as _register_auth_audit  # noqa: E402

_register_auth_audit(agent_group)
# `cct-audit` — READ-ONLY sweep of the Telegram rail: which specs DECLARE
# `server:claude-code-telegrammer`, and which of them actually resolve a
# CCT_BOT_TOKEN_<SLOT>. The two are chosen independently — candidates are
# derived from the agent NAME, the pool is named by whoever wrote it — and
# nothing checked they agree, so a mismatch made an agent start perfectly,
# report healthy, and be MUTE and DEAF on Telegram (outage 2026-08-12). The
# start-time alarm closes the class going forward; this answers it for the
# agents already running, without touching one of them.
from ._agents_cct_audit import register as _register_cct_audit  # noqa: E402

_register_cct_audit(agent_group)
from ._agents_reconcile_turn_bridge import (  # noqa: E402
    register as _register_reconcile_turn_bridge,
)

_register_reconcile_turn_bridge(agent_group)
# `state` — the ONE state shape, returned for every agent, always. Each signal
# is True / False / None (COULD NOT DETERMINE), folded by a single pure rule
# instead of by whatever subset each call site happened to hold. It exists
# because `auth-status` and `list`, asked minutes apart on one host, returned
# DIFFERENT POPULATIONS and neither could notice. An agent it cannot read gets
# an all-None ROW rather than vanishing, and every reading is archived with its
# RAW pane captures so a verdict can be re-examined rather than merely believed.
from ._agents_state import register as _register_agents_state  # noqa: E402

_register_agents_state(agent_group)
# Prompt delivery has ONE public CLI: `send`. It uses the agent's native HTTP
# `/v1/turn` boundary, accepts the responder-issued scitex-dev StatusCode
# exchange receipt, and reconciles that exchange to a final result. The retired
# `deliver` verb selected a second route which pasted text and Enter into tmux;
# no timing-sensitive keyboard injector is registered as a communication CLI.
# `rename` — the ONE verb that moves an agent's name in every place it is
# written: the spec dir, the spec's own self-references (labels, workdir,
# overlay path, state-db path, and the SCITEX_TODO_AGENT_ID board
# identity), the overlay/runtime dirs, the registry entry, the state.db
# rows, AND the agent's task cards. Renaming by hand orphans the cards —
# the board still knows the agent by its old id and nothing says so.
# Atomic: every step records its inverse, any failure rolls the lot back.
agent_group.add_command(_rebind(_rename_impl, "rename"))
agent_group.add_command(_rebind(_delete_impl, "delete"))
agent_group.add_command(_rebind(_forget_impl, "forget"))
# PR-3 — in-SIF-native spawn verb with wire-stable outcome JSON +
# table-mapped exit code. Distinct from `start` (the legacy local-
# materialise-then-maybe-broker verb): `spawn-from-here` ALWAYS
# POSTs to the host listen.
from ._spawn_from_here import spawn_from_here as _spawn_from_here_impl  # noqa: E402

agent_group.add_command(_rebind(_spawn_from_here_impl, "spawn-from-here"))
# `relocate` — move an agent to a DIFFERENT HOST. The agent relocates; the host
# does not, and identity/count are unchanged (1 -> 1). Distinct from `twin`,
# which changes WHAT an agent does and takes the count to two. Dry-run only for
# now: it reports what must be true about the target BEFORE anything is touched,
# and refuses to execute while the cross-host transcript transport is unbuilt.
from ._relocate_cmd import register as _register_relocate  # noqa: E402

_register_relocate(agent_group)

# Polysemous noun-leaves (allowed under noun groups by §1 loosening)
agent_group.add_command(_rebind(_status_impl, "list"))
# `list-activity`: what each agent does now, also those outside sac. Its own leaf:
# `list` answers what sac has registered, and other hosts parse its JSON.
from ._agents_list_activity import register as _register_list_activity  # noqa: E402

_register_list_activity(agent_group)
# `status` is a muscle-memory alias for `list` — the top-level CLI
# help text + the README example call out `sac agents status`, and
# operators expect it to exist (foundation-polish bug 2).
agent_group.add_command(_rebind(_status_impl, "status"))
agent_group.add_command(_rebind(_tail_impl, "tail"))
agent_group.add_command(_rebind(_health_impl, "health"))
# `auth-status` — prompt-anchored TUI login-stuck report (near-prompt banner +
# distance-frozen across two captures). The reliable version of the operator's
# ad-hoc auth health check; distinct from `health` (per-agent heartbeat/
# watchdog). See cli_pkg/_auth_status + _runners/_tmux/auth_status.
from ._auth_status import auth_status as _auth_status_impl  # noqa: E402

agent_group.add_command(_rebind(_auth_status_impl, "show-auth-status"))
agent_group.add_command(
    _rebind(
        _auth_status_impl,
        "auth-status",
        hidden=True,
        deprecated="Use sac agents show-auth-status.",
    )
)

# Verb leaves
agent_group.add_command(_rebind(_find_impl, "find"))
agent_group.add_command(_rebind(_roles_impl, "list-roles"))
agent_group.add_command(
    _rebind(_roles_impl, "roles", hidden=True, deprecated="Use sac agents list-roles.")
)
agent_group.add_command(_rebind(_recall_impl, "recall"))
agent_group.add_command(_rebind(_check_impl, "check"))
agent_group.add_command(_rebind(_send_impl, "send"))
# `attach` — hand the terminal to a running agent's TUI (tmux) session.
agent_group.add_command(_rebind(_attach_impl, "attach"))
# `explain` — render the FULL effective launch plan (mounts, --pwd, env,
# skills, prompts) WITHOUT launching, so the caller sees exactly what
# `start` will do (No-Surprise). Already named; no _rebind needed.
agent_group.add_command(_explain_impl)
# F-CS8 prune — dry-run-by-default purge of the two known workdir
# bloat sources (.pending/ records + merged-only worktrees/agent-*).
agent_group.add_command(_rebind(_prune_claude_impl, "prune-claude"))
# F-CS8 audit-driven archive — closes the start-hook banner-to-action
# loop by moving every audit ``bloat_sources`` entry to
# ``<workdir>/.claude/.archived-<UTC>/<rel_path>/``. Complements
# ``prune-claude`` (the narrower, dry-run-first, two-bucket scheme):
# this command is the wide audit-driven button.
agent_group.add_command(_rebind(_archive_claude_bloat_impl, "archive-claude-bloat"))
# `refresh-acl` — re-publish every fleet agent's ACL/group policy from
# its CURRENT on-disk spec into node_comms_policy, with NO agent
# relaunch. The operator's post-restart activation step after a group-
# model change: `systemctl --user restart sac-listen && sac agents
# refresh-acl` brings the new group mesh live without a fleet relaunch.
from .refresh_acl import refresh_acl as _refresh_acl_impl  # noqa: E402

agent_group.add_command(_refresh_acl_impl)
# `link-specs` — install a selected, git-backed agent definition tree as the
# live SAC path without destroying the prior live copy. Dry-run is the
# default; apply archives every replaced entry and atomically publishes the
# links only after the entire batch passes preflight.
from ._agents_link_specs import register as _register_link_specs  # noqa: E402

_register_link_specs(agent_group)

_register_restore_worktree(agent_group)
_register_convert_history(agent_group)
# `migrate-layers` — step 3 of the to_home_layers migration: write into each
# spec the ``to_home`` cascade it ALREADY resolves, so what an agent inherits
# is readable from the spec instead of only derivable by re-running the
# resolver. Dry-run by default. Behaviour-preserving by construction AND by
# measurement: the apply compares what every agent ARMS before and after and
# restores every original unless they are identical over the whole population.
# Agent-spec-scoped, so it lives here rather than under a new top-level noun
# that would outlive the one-shot verb needing it.
from ._agents_migrate_layers import register as _register_migrate_layers  # noqa: E402

_register_migrate_layers(agent_group)

# `migrate-engines` — the roll-over `config._engine_types` names but does not
# ship: give every spec a `spec.engines` block so HARNESS and ENGINE are
# separate axes and any agent can start on the Qwen gateway instead of Claude.
# 1 of 119 specs declares the block today. Same shape as `migrate-layers`
# (dry-run by default, `--apply` is the act, `--json` for machines) plus the
# two things a 119-file rewrite needs and a one-line insert did not: a unified
# diff per spec, and batching by --agent / --host / --limit. Agent-spec-scoped,
# so it lives here rather than under a new top-level noun.
from ._agents_migrate_engines import register as _register_migrate_engines  # noqa: E402

_register_migrate_engines(agent_group)

from ._agents_migrate_images import register as _register_migrate_images  # noqa: E402

_register_migrate_images(agent_group)

# `scratch-migrate` — ADR-0024: move each STOPPED agent's overlay-upper
# ``/uvwork`` (11.7 GB for sac alone on the root LV, measured 2026-09-03)
# onto the host scratch volume where sac now binds ``/uvwork`` from. Same
# shape as `migrate-layers`: dry-run by default, `--apply` is the act,
# running agents refused by name, `--json` for machines.
from ._agents_scratch_migrate import register as _register_scratch_migrate  # noqa: E402

_register_scratch_migrate(agent_group)

from ._agents_provision_cards_notify import (  # noqa: E402
    register as _register_provision_cards_notify,
)

_register_provision_cards_notify(agent_group)

from ._agents_sync_cards_store_credential import (  # noqa: E402
    register as _register_sync_cards_store_credential,
)

_register_sync_cards_store_credential(agent_group)

# `declare-a2a-host` — one-shot fleet sweep making every spec state its own
# a2a bind address instead of inheriting one from a code default. Sits beside
# `refresh-acl` because it is the same shape: reads every spec in the
# user-scope registry, safe to re-run, dry-run by default. Writes the value
# the code already falls back to, so it changes what specs SAY and not what
# agents BIND.
from ._declare_a2a_host import declare_a2a_host as _declare_a2a_host_impl  # noqa: E402

agent_group.add_command(_declare_a2a_host_impl)

__all__ = ["agent_group"]
