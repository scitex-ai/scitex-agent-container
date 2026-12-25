"""``sac agents resume-rate-limited`` — wake agents whose rate wall has lifted.

The operator's window onto :mod:`.._ratelimit`, and the THIRD sibling of
``sac agents reconcile`` (corpses) and ``sac agents restart-login-expired``
(auth wedges). Those two divide agent liveness between them and a provider
rate wall falls in the gap: the tmux session is alive, so ``reconcile`` hands
off, and the banner is not an auth banner, so the auth healer's matcher
excludes it — deliberately, saying *a restart does not fix a rate wall*.

Which is true, and points at what this verb does instead. A rate wall is a
PAUSE WITH A PUBLISHED END TIME. Nothing is broken; the agent simply stopped
mid-turn and nothing inside it will ever notice the wall came down, because
the thing that would have noticed IS the turn that stopped. So this verb
waits for the reset the provider itself printed, and then continues the agent
— it never restarts one, because restarting would destroy the context that
made resuming worth doing.

Rendering rule (inherited from the siblings): there is no quiet path. Every
agent this pass touched gets a line saying what we concluded and WHY.
"""

from __future__ import annotations

import json

import click

from .._logging import render_rich
from .._ratelimit import DEFAULT_INTERVAL, DEFAULT_PASS_CAP, Verdict, resume_pass
from ._helpers import _json_flag
from ._recovery_command_preview import emit_preview

#: Colour per verdict. Anything that leaves an agent parked is loud on purpose;
#: magenta is reserved for "we could not determine this", which must never read
#: as a clean line.
_STYLE = {
    Verdict.RESUMED: ("green", "RESUMED"),
    Verdict.SWITCHED: ("green", "SWITCHED"),
    Verdict.MOVED_EARLY: ("green", "MOVED-EARLY"),
    Verdict.WAITING: ("cyan", "WAITING"),
    Verdict.ALREADY_ON_TARGET: ("cyan", "ALREADY-ON-TARGET"),
    Verdict.WOULD_RESUME: ("yellow", "WOULD-RESUME"),
    Verdict.WOULD_SWITCH: ("yellow", "WOULD-SWITCH"),
    Verdict.WOULD_MOVE: ("yellow", "WOULD-MOVE"),
    Verdict.COOLING_DOWN: ("yellow", "COOLING-DOWN"),
    Verdict.CAPPED: ("yellow", "CAPPED"),
    Verdict.OVER_BUDGET: ("red", "OVER-BUDGET"),
    Verdict.FAILED: ("red", "FAILED"),
    Verdict.SWITCH_FAILED: ("red", "SWITCH-FAILED"),
    Verdict.ONE_ACCOUNT: ("red", "ONE-ACCOUNT"),
    Verdict.NO_FREE_ACCOUNT: ("red", "NO-FREE-ACCOUNT"),
    Verdict.RESET_UNKNOWN: ("magenta", "RESET-UNKNOWN"),
    Verdict.SWITCH_UNVERIFIED: ("magenta", "SWITCH-UNVERIFIED"),
    Verdict.UNREADABLE: ("magenta", "UNREADABLE"),
    Verdict.BUDGET_UNKNOWN: ("magenta", "BUDGET-UNKNOWN"),
}

#: Verdicts printed per agent. The three omitted ones — NOT-MANAGED,
#: NO-SESSION and NOT-LIMITED — are the overwhelming majority of a healthy
#: fleet and say nothing an operator needs per agent; they are carried by the
#: count line instead. That is not tidiness: an earlier sibling printed its
#: equivalent population every pass and produced 93,778 identical lines in a
#: 32 MB timer log, which buries the handful of lines that matter.
_ALWAYS_SHOWN = tuple(_STYLE)


def _print_report(report) -> None:
    colour, label = _STYLE.get(report.verdict, ("white", report.verdict.value))
    # soft_wrap: a wrapped agent name is one you cannot grep out of a timer log.
    render_rich(f"[{colour}]{label:<15}[/{colour}] {report.name}", __name__)
    render_rich(f"    [dim]{report.detail}[/dim]", __name__)


@click.command(name="resume-rate-limited")
@click.option(
    "--apply",
    "--yes",
    "-y",
    "apply",
    is_flag=True,
    default=False,
    help="Request guarded recovery; aliases --yes/-y. Checks may record pass state.",
)
@click.option(
    "--check",
    "check",
    is_flag=True,
    default=False,
    help="Observe without recovery actions; may record pass state (the default).",
)
@click.option(
    "--limit",
    type=int,
    default=DEFAULT_PASS_CAP,
    show_default=True,
    help="Global cap on resumes in ONE pass — the blast radius of a bad tick.",
)
@click.option(
    "--interval",
    type=float,
    default=DEFAULT_INTERVAL,
    show_default=True,
    help="Seconds between the two pane captures used for the frozen check.",
)
@click.option(
    "--switch-model",
    "switch_model",
    is_flag=True,
    default=False,
    help="Also handle the MODEL-CAP shape: an agent frozen behind a Fable cap "
    "is moved onto opus[1m] and kicked. OFF by default — without it this "
    "command behaves exactly as it did before the branch existed. Needs "
    "--apply/--yes to type anything.",
)
@click.option(
    "--switch-account",
    "switch_account",
    is_flag=True,
    default=False,
    help="Do not wait when the spec names several accounts and one has quota "
    "left: restart the agent on it with the same conversation. OFF by default; "
    "needs --apply/--yes to restart anything.",
)
@click.option(
    "--move-before-limit",
    "move_before_limit",
    is_flag=True,
    default=False,
    help="Also move an idle Claude Code agent whose account has less than 10% of "
    "its quota left, when another account has clearly more. OFF by default; "
    "needs --switch-account.",
)
@click.option(
    "--engine-when-used-up",
    "engine_when_used_up",
    is_flag=True,
    default=False,
    help="When no account can run, restart an agent on the Codex engine its spec "
    "names in engine_when_used_up, and bring it back later. Its conversation then "
    "goes to OpenAI. OFF by default; needs --switch-account.",
)
@click.option(
    "--several-accounts-only",
    "several_accounts_only",
    is_flag=True,
    default=False,
    help="Never touch an agent whose spec does not name several accounts; one "
    "that is at its limit is only reported. With --engine-when-used-up, an engine in "
    "engine_when_used_up counts as another account.",
)
@click.option(
    "--alarm-command",
    default="",
    metavar="COMMAND",
    help="Run COMMAND once for agents that newly stand still at their limit, with "
    "the agents as JSON on its standard input. Needs --apply/--yes.",
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Describe arguments only; no observation or state recording.",
)
@click.option("--json", "as_json", is_flag=True, help="Output as JSON (for timers).")
@click.pass_context
def resume_rate_limited(
    ctx: click.Context,
    apply: bool,
    check: bool,
    dry_run: bool,
    limit: int,
    interval: float,
    switch_model: bool,
    switch_account: bool,
    move_before_limit: bool,
    engine_when_used_up: bool,
    several_accounts_only: bool,
    alarm_command: str,
    as_json: bool,
) -> None:
    """Resume LIVE agents parked behind a provider rate wall that has RESET.

    --dry-run reports arguments only, without pane captures, history or pass
    recording. Default/--check still runs observation and may record state.
    --yes/-y aliases --apply; approval conflicts with --dry-run or --check.

    \b
    Detect (observational pass — the DEFAULT):
      $ sac agents resume-rate-limited
      $ sac agents resume-rate-limited --check --json
    \b
    Remedy:
      $ sac agents resume-rate-limited --yes
      $ sac agents resume-rate-limited --dry-run --json

    THE RULE — the wall's own clock decides, and only a frozen pane qualifies:

    \b
      no session          a CORPSE. `sac agents reconcile`'s, not this verb's.
      pane ADVANCING      the agent is working (or quoting the incident in
                          prose). Never touched.
      wall STILL UP       HELD, on purpose, and this exits 0. Waiting is the
                          normal state during a limit, not a fault — and it is
                          what makes hammering a live limit impossible here.
      reset UNREADABLE    HELD and REPORTED (exit 2). A guessed reset is how a
                          reviver starts burning the quota that ends the outage.
      wall LIFTED         resumed, through the VERIFIED delivery path, which
                          proves the nudge left the compose box. A nudge that
                          merely lands in the composer and is never submitted
                          is indistinguishable from the outage itself.

    \b
    THE MODEL-CAP BRANCH (--switch-model, OFF by default):
      $ sac agents resume-rate-limited --switch-model
      $ sac agents resume-rate-limited --apply --switch-model

    A rate wall publishes an end; a MODEL cap does not. Measured 2026-09-06:
    a Fable-family agent answered the operator's messages with "You've
    reached your Fable limit ... switch models with /model" — no reset
    clause, so the rule above correctly reports NOT-LIMITED and the agent
    stays silent forever. With --switch-model such an agent is moved onto
    opus[1m] instead of waited on: /model opus[1m], Enter to confirm, then a
    kick, THREE SECONDS APART, and finally a fresh capture that must PROVE
    the cap is gone. A switch that cannot be proven is SWITCH-UNVERIFIED and
    exits 2 — never a claimed recovery. Only an agent whose model family sac
    can NAME is touched — its spec on a Fable model, or its spec on another
    Claude family while the pane's banner names Fable (a spec lags a switch
    made in the TUI). An agent sac cannot name a family for — a local-model
    agent, or a spec carrying no model — is NEVER switched, however its pane
    reads; every other agent keeps the verdict it has today.

    \b
    SEVERAL ACCOUNTS (--switch-account, OFF by default):
      $ sac agents resume-rate-limited --switch-account
      $ sac agents resume-rate-limited --apply --switch-account
      $ sac agents resume-rate-limited --apply --switch-account \\
            --alarm-command /path/to/tell-me

    \b
    BEFORE THE LIMIT (--move-before-limit, OFF by default):
      $ sac agents resume-rate-limited --switch-account --move-before-limit
      $ sac agents resume-rate-limited --apply --switch-account --move-before-limit

    The first line changes nothing and names for every agent why it would or
    would not move. An agent moves only while it is idle: no turn, no unsent
    text, no background shell or subagent. It moves early at most once in three
    hours, and at most one agent per pass goes to the same account.

    \b
    ON ANOTHER ENGINE (--engine-when-used-up, OFF by default):
      $ sac agents resume-rate-limited --switch-account --engine-when-used-up
      $ sac agents resume-rate-limited --apply --switch-account --engine-when-used-up

    Only for agents whose spec names a Codex engine in engine_when_used_up. When
    no Claude account can run, such an agent is restarted on Codex with its
    conversation, which then goes to OpenAI. It comes back while it is idle, after
    at least 5 hours, when a Claude account has 30% or more left; at the limit of
    all GPT accounts it comes back as soon as any Claude account can run.

    Without these switches the agent is CONTINUED, never restarted: its session, context and
    conversation all survived the wall. Rate-limited exactly like its siblings
    (30-min/agent debounce, <=2/agent/hour, --limit per pass); an agent that
    cannot be woken is RECORDED as degraded rather than nudged forever.

    Exits 0 when nothing is parked or everything parked is legitimately
    waiting, 1 when a resume was owed and not delivered, and 2 when something
    could not be determined — an unreadable pane, an unreadable reset clause,
    or an unreadable resume history.
    """
    if apply and dry_run:
        raise click.UsageError("--dry-run cannot be combined with --apply/--yes/-y")
    if apply and check:
        raise click.UsageError(
            "--apply/--yes and --check are contradictory. Use --dry-run for "
            "arguments only, or --apply/--yes to request guarded recovery."
        )

    if move_before_limit and not switch_account:
        raise click.UsageError("--move-before-limit needs --switch-account")
    if engine_when_used_up and not switch_account:
        raise click.UsageError("--engine-when-used-up needs --switch-account")

    if dry_run:
        emit_preview(
            "resume-rate-limited",
            limit=limit,
            interval=interval,
            switch_model=switch_model,
            switch_account=switch_account,
            move_before_limit=move_before_limit,
            engine_when_used_up=engine_when_used_up,
            several_accounts_only=several_accounts_only,
            **({"alarm_command": alarm_command} if alarm_command else {}),
        )
        return

    outcome = resume_pass(
        apply=apply,
        limit=limit,
        interval=interval,
        switch_model=switch_model,
        switch_account=switch_account,
        move_before_limit=move_before_limit,
        engine_when_used_up=engine_when_used_up,
        several_accounts_only=several_accounts_only,
    )
    code = outcome.exit_code()
    if alarm_command and apply:
        from .._ratelimit._tell import tell_once

        tell_once(outcome.reports, alarm_command)

    if _json_flag(ctx, as_json):
        click.echo(
            json.dumps(
                {
                    "mode": "apply" if apply else "check",
                    "switch_model": switch_model,
                    "switch_account": switch_account,
                    "move_before_limit": move_before_limit,
                    "engine_when_used_up": engine_when_used_up,
                    "several_accounts_only": several_accounts_only,
                    "exit_code": code,
                    "counts": outcome.counts(),
                    "pass_recorded": outcome.heartbeat_ok,
                    "agents": [r.to_dict() for r in outcome.reports],
                },
                indent=2,
            )
        )
        raise SystemExit(code)

    mode = "apply" if apply else "check (records pass state)"
    # A check of these moves names the reason for every agent. A timer does not:
    # that would be the same lines every five minutes.
    every = (move_before_limit or engine_when_used_up) and not apply
    shown = outcome.reports if every else outcome.of(*_ALWAYS_SHOWN)
    render_rich(
        f"[bold]sac agents resume-rate-limited[/bold]  {mode} — "
        f"{len(shown)} agent(s) to report, "
        f"{len(outcome.reports) - len(shown)} with nothing to report\n",
        __name__,
    )
    for report in shown:
        _print_report(report)

    counts = outcome.counts()
    if counts:
        render_rich(
            "\n" + "  ".join(f"{k.lower()}={v}" for k, v in sorted(counts.items())),
            __name__,
        )

    stuck = outcome.of(Verdict.FAILED, Verdict.OVER_BUDGET, Verdict.SWITCH_FAILED)
    if stuck:
        render_rich(
            f"\n[red]{len(stuck)} agent(s) are STILL parked and sac could not "
            f"get them working again.[/red] Each is recorded as degraded.",
            __name__,
        )
    blind = outcome.of(
        Verdict.RESET_UNKNOWN, Verdict.UNREADABLE, Verdict.SWITCH_UNVERIFIED
    )
    if blind:
        render_rich(
            f"\n[magenta]{len(blind)} agent(s) could not be DETERMINED.[/magenta] "
            f"A wall whose reset clause does not parse needs a new pattern in "
            f"_ratelimit._banner; a switch whose outcome the pane will not show "
            f"needs a human to look at that pane. Nothing here can resolve "
            f"either by guessing.",
            __name__,
        )
    if not outcome.heartbeat_ok:
        render_rich(
            "\n[yellow]note:[/yellow] this pass could not record that it RAN. "
            "A silent enforcer and a satisfied one look identical.",
            __name__,
        )
    raise SystemExit(code)


def register(agent_group) -> None:
    agent_group.add_command(resume_rate_limited)
