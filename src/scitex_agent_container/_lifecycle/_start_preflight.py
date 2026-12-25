"""Pre-flight helpers for ``agent_start`` — liveness, account rotation,
strict-drift resolution, and launch-time spec-source drift.

Extracted from ``_start.py`` (split for the 512-line module limit).
``_start.agent_start`` imports these; behaviour is unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from .._logging import write_stream
from ..config import AgentConfig


def _verify_real_liveness(
    config: AgentConfig,
    runtime,
    *,
    instances_oracle: Callable[[], list[dict]] | None = None,
) -> bool:
    """Return True iff the agent is *demonstrably* running on this host.

    The pre-fix call site treated ``registry.exists(name) and
    runtime.is_running(config)`` as the already-running signal. Both
    are necessary but not sufficient:

      * ``registry.exists`` is a JSON file on disk — a forced ``rm``,
        a stale entry from a prior boot, or a crash-during-write leaves
        the file behind even though no agent is running.
      * ``runtime.is_running`` checks the per-runtime PID file with
        ``os.kill(pid, 0)`` — on a Linux PID-wraparound the same pid
        can belong to a completely unrelated process and the probe
        returns True.

    Either of those false positives causes the no-op branch in
    :func:`agent_start` to swallow a real start request silently and
    return rc=0. The cross-host ``instances`` table is the third
    independent signal — it is written by ``record_local_instance``
    inside the *real* start path and removed by ``agent_stop`` /
    ``cleanup_stale``. We require an active row before treating the
    agent as already-running. If the row is absent, the registry/PID
    pair is inconsistent → fall through to a real start instead of
    the silent no-op.

    The ``instances_oracle`` seam is the no-mocks knob for tests; it
    defaults to a host-unfiltered :func:`state_store.list_active_instances`
    call (we want ANY active row for the name, not just rows on the
    current host — handover may have moved it).
    """
    if instances_oracle is None:
        from .._state.state_store import list_active_instances as _default

        def instances_oracle():  # type: ignore[no-redef]
            # Explicit host=None so the call is unambiguous and the
            # fixture-isolated test reads through the same module.
            return _default(host=None)

    try:
        rows = instances_oracle()
    except Exception:
        # stx-allow: fallback (reason: a missing/locked state.db must
        # not block the start path; degrade to "no liveness evidence"
        # which causes the caller to launch fresh rather than silently
        # no-op)
        return False
    for row in rows or ():
        if row.get("name") == config.name:
            return True
    return False


def _resolve_strict_drift(strict_drift: bool | None) -> bool:
    """Return the invariant lifecycle policy: authority checks are strict.

    The argument remains temporarily for Python-call compatibility.  Neither
    ``False`` nor legacy environment variables weaken the authority boundary;
    acceptable detached snapshots are decided by immutable identity policy.
    """
    del strict_drift
    return True


def _slug_of_credentials_file(path: Path) -> str:
    """Return the account slug for a ``.credentials.json`` path.

    The slug is the file's PARENT directory name — the fleet layout is
    ``~/.scitex/agent-container/accounts/<slug>/.credentials.json`` and
    ``<slug>`` is exactly the stored-account name the quota-aware picker
    (:func:`_creds.pick_healthy_account`) keys off (see
    :func:`_creds._pick_healthy.account_health`).
    """
    return path.parent.name


def _rotate_among_credentials_files(
    config: AgentConfig,
    paths: list[str],
    *,
    log_stream: Any = None,
    now: float | None = None,
    usage_5h: Mapping[str, float] | None = None,
    usage_7d: Mapping[str, float] | None = None,
    quota_cache_path: Path | str | None = None,
) -> None:
    """Pick ONE credentials file from the pool, quota-aware, and bind it.

    ``paths`` is the account POOL (``spec.claude.credentials_files``, or
    the singular ``spec.claude.credentials_file`` treated as a 1-element
    pool). Each entry's account SLUG is its parent-dir name. We hand the
    slug list to :func:`_creds.pick_healthy_account` so the SAME
    quota-conditional pick used for named accounts chooses among exactly
    the listed accounts — token freshness as the hard gate, then avoid
    5h-blocked and 7d-near-capped accounts, then LOAD-BALANCE the
    winning tier across the fleet (``spread_key=config.name`` →
    7d-headroom-weighted rendezvous hash, so a bulk restart spreads
    agents over the healthy accounts instead of stacking them all onto
    one; see :mod:`_creds._quota_rank`). The pool is then collapsed down
    to the picked entry by writing it into
    ``config.claude.credentials_file`` — the field every downstream auth
    path (``runtimes._apptainer_auth.auth_argv`` /
    ``credentials_file_bind``) already resolves. Downstream binding is
    therefore UNCHANGED; this only decides WHICH file it binds.

    ``preferred`` (churn minimisation) is ONLY a genuine pin: the spec's
    ``claude.account`` when it is one of the listed slugs, else the slug
    of the currently-effective ``credentials_file`` when it is listed.
    The first listed entry is deliberately NOT treated as preferred —
    that made every fleet agent "prefer" the same account and defeated
    the spread (2026-07 ``sac-restart --all-running`` incident).

    Health probing reads each slug's snapshot from the pool's common
    parent-of-parent directory (``store_dir``) so the freshness/quota
    check inspects the EXACT listed files — this works for the fleet
    ``accounts/`` layout and for custom locations alike. When the entries
    span different parent dirs, ``store_dir`` falls back to the default
    SciTeX account-store cascade.

    Fail-loud: when NO listed entry has a usable (non-expired) snapshot,
    :class:`_creds.NoHealthyAccountError` propagates (agent NOT started).
    Back-compat: a 1-element pool whose one snapshot is healthy resolves
    to that exact file (no-op — ``credentials_file`` unchanged, no log).
    A pool of TWO OR MORE always narrates the pick, INCLUDING when the
    winner is the entry already bound — see the guard below.
    """
    from .._creds import POLICY_BURN, pick_healthy_account, resolve_7d_policy
    from ._quota_evidence import pick_with_quota_evidence

    entries: list[tuple[str, Path]] = []
    grandparents: set[str] = set()
    for raw in paths:
        p = Path(str(raw)).expanduser()
        entries.append((_slug_of_credentials_file(p), p))
        grandparents.add(str(p.parent.parent))
    slugs = [slug for slug, _ in entries]

    # Common parent-of-parent = the account store dir. When every listed
    # file lives under the same dir (the fleet layout), pass it so the
    # health probe reads the EXACT listed files; otherwise degrade to the
    # default store cascade (store_dir=None).
    store_dir: Path | None = (
        entries[0][1].parent.parent if len(grandparents) == 1 else None
    )

    # The 7d spend policy (env: SAC_CREDS_7D_POLICY). Fail-loud on an
    # invalid value — an operator who asked for a policy must never
    # silently get another. Default stays "spread": burn-to-zero is
    # GATED on the fleet reconciler (see _creds._spend_policy).
    policy = resolve_7d_policy()

    claude = config.claude
    # Preferred = a GENUINE pin only: the spec's named account when it is
    # one of the listed slugs, else the currently-effective
    # credentials_file's slug when it is listed. NOT the first listed
    # entry — see the docstring (fleet-stacking incident). Under
    # POLICY_BURN the prior-slug churn-minimisation is dropped too:
    # keeping the previously-bound file would freeze the pool and defeat
    # draining the near-cap bucket (a named spec pin still holds).
    account = str(getattr(claude, "account", "") or "").strip()
    prior = str(getattr(claude, "credentials_file", "") or "").strip()
    prior_slug = _slug_of_credentials_file(Path(prior)) if prior else ""
    if account in slugs:
        preferred: str | None = account
    elif prior_slug in slugs and policy != POLICY_BURN:
        preferred = prior_slug
    else:
        preferred = None

    def _pick(require_quota_evidence: bool) -> str:
        return pick_healthy_account(
            preferred,
            candidates=slugs,
            store_dir=store_dir,
            now=now,
            usage_5h=usage_5h,
            usage_7d=usage_7d,
            quota_cache_path=quota_cache_path,
            spread_key=config.name,
            policy=policy,
            require_quota_evidence=require_quota_evidence,
        )

    # Boot gate (constitution §2 — unknown is not "OK"). Arming it is NOT the
    # same question as "does a cache file exist": that predicate disarms the
    # gate on exactly the host it was built for (see ._quota_evidence for the
    # scitex-02 measurement). The helper builds the missing evidence first, and
    # only degrades — loudly, never silently — when it genuinely cannot.
    picked = pick_with_quota_evidence(
        _pick,
        agent_name=config.name,
        quota_cache_path=quota_cache_path,
        store_dir=store_dir,
        log_stream=log_stream,
    )

    picked_path = next(p for slug, p in entries if slug == picked)
    claude.credentials_file = str(picked_path)

    # SILENT ONLY WHEN NOTHING WAS CHOSEN. This guard used to read
    # ``str(picked_path) == prior`` — "the binding did not move, so say
    # nothing" — which is backwards for a POOL: re-confirming one account
    # over two REJECTED siblings is the decision the operator most needs to
    # see, and it is the COMMON case, because churn-minimisation prefers the
    # currently-bound entry whenever it is still healthy. Measured 2026-08-11
    # on the live ``scitex-agent-container`` spec (a 3-entry pool): the picker
    # re-confirmed the bound account every boot, so start/restart narrated the
    # account NEVER — the pick was correct and 100% invisible. A 1-element
    # pool genuinely made no choice; that one stays quiet.
    if len(entries) <= 1 and str(picked_path) == prior:
        return  # 1-element pool kept its only entry — no choice, no log.

    from .._creds import (
        account_5h_usage,
        account_7d_reset_at,
        account_7d_usage,
        audit_candidates,
        pick_audit_parts,
    )

    # EVERY ranking input, per candidate — the pick must be auditable
    # (operator 2026-07-17: the notice named criteria but not inputs, so
    # a reasoned pick was indistinguishable from a lucky one). Reads the
    # same caches the pick read; never a token.
    u5 = {
        s: account_5h_usage(s, usage_5h=usage_5h, quota_cache_path=quota_cache_path)
        for s in slugs
    }
    u7 = {
        s: account_7d_usage(s, usage_7d=usage_7d, quota_cache_path=quota_cache_path)
        for s in slugs
    }
    r7 = {s: account_7d_reset_at(s, quota_cache_path=quota_cache_path) for s in slugs}
    records = audit_candidates(slugs, u5, u7, reset_7d=r7, now=now)

    def fmt(v: float | None) -> str:
        return "?" if v is None else f"{v:.0f}%"

    rationale = (
        "token-fresh gate, 5h-blocked excluded, then HIGHEST 7d usage — "
        "burn the perishable weekly bucket to zero — tie-break soonest "
        "7d reset"
        if policy == POLICY_BURN
        else "token-fresh gate, avoids 5h-blocked and 7d-near-capped "
        "accounts, load-balanced per agent by 7d headroom; time-to-reset "
        "counts only within the 2h expiring horizon"
    )
    ranking = "\n".join(f"      {part}" for part in pick_audit_parts(records))
    headline = (
        f"{config.name}: account {picked} "
        f"(5h={fmt(u5.get(picked))} 7d={fmt(u7.get(picked))})"
    )
    detail = (
        f"  file:          {picked_path}\n"
        f"  policy={policy} — {rationale}\n"
        f"  ranking inputs:\n{ranking}"
    )
    # A caller-supplied stream means the notice is being CAPTURED to be
    # discarded (preflight_from_config_path's dry-probe suppression), so it
    # must not reach a logger at all.
    if log_stream is not None:
        write_stream(f"[sac:creds] {headline}\n{detail}", log_stream)
        return

    from ..cli_pkg._helpers._console import system_msg

    # SUCCESS (31), NOT "info" (20). THE HANDLERS ARE THE THRESHOLD THAT
    # DECIDES, AND THEY SIT AT 30.
    #
    # This line has now been raised twice for the same reason and stayed
    # invisible both times:
    #   - originally "dim"  -> DEBUG (10)
    #   - 2026-08-11 "info" -> INFO  (20), chosen against the PROJECT LOGGER's
    #     effective level, which was measured at 20 and looked sufficient.
    #
    # It is not sufficient, because the logger's level is not what filters:
    #
    #     logger level      0  NOTSET
    #     effective level  30  WARN
    #     handlers         LazyStderrStreamHandler(WARN), RotatingFileHandler(WARN)
    #
    # Anything below 30 is dropped at the HANDLER, so both fixes moved the
    # number without crossing the line that matters. Measured 2026-08-15 on the
    # live scitex-dev spec: a 4-entry pool, a real pick (scitex-01-scitex-ai),
    # and NOTHING printed. The operator's words: 「this is really crazy that no
    # info shown for which account selected」.
    #
    # SUCCESS is the right level rather than WARNING: binding an account is a
    # normal, successful outcome, and dressing it as a warning would train
    # people to ignore warnings. It renders green as "SUCC:".
    system_msg(headline, style="success")

    # THE RATIONALE IS PROPORTIONATE TO THE DECISION.
    # A pick that CHANGED the binding is a rotation and deserves its full
    # audit — which account, on what policy, against which candidates. A pick
    # that merely re-confirmed the current binding is the common case (churn
    # minimisation prefers the bound entry whenever it is still healthy), and
    # printing six lines of ranking inputs on every restart to say "no change"
    # is how a useful notice becomes scrollback nobody reads.
    #
    # The headline above is emitted either way, so "which account" is never
    # silent — only the "why" is conditional.
    rotated = str(picked_path) != prior
    system_msg(detail, style="success" if rotated else "info")


def _rotate_to_healthy_account(
    config: AgentConfig,
    *,
    log_stream: Any = None,
    now: float | None = None,
    usage_5h: Mapping[str, float] | None = None,
    usage_7d: Mapping[str, float] | None = None,
    quota_cache_path: Path | str | None = None,
) -> None:
    """Rotate the agent's credential to a healthy stored account.

    CREDS-PHASE1 wiring. Two account-pool entry points, checked in order:

    1. **Account POOL** — ``spec.claude.credentials_files`` (plural), or
       the singular ``spec.claude.credentials_file`` treated as a
       1-element pool. When non-empty, delegate to
       :func:`_rotate_among_credentials_files`: derive each entry's
       account slug (parent-dir name), let :func:`_creds.
       pick_healthy_account` choose the quota-aware winner among exactly
       the listed accounts, and collapse the pool to the picked file via
       ``config.claude.credentials_file``. THIS is the wiring that makes
       the quota-aware pick (PR #583/#584) affect ``credentials_file``-
       pinned fleet agents — previously such agents bypassed the pick
       entirely (this function returned early on empty ``account``).

    2. **Named account** — ``spec.claude.account`` non-empty. Keep the
       pinned account when its snapshot is healthy AND its quota is not
       known-bad (5h-blocked / 7d-near-capped); otherwise rotate
       ``config.claude.account`` to the ranked fresh account
       (load-balanced per agent — ``spread_key=config.name``). For an
       unpinned agent (no pool, no account) the runtime continues to
       bind the host's live ``.credentials.json`` untouched.

    In every case a total absence of a usable (non-expired) snapshot
    raises :class:`_creds.NoHealthyAccountError` (fail loud, no silent
    stale-token launch). See :mod:`scitex_agent_container._creds.
    _pick_healthy` for the health model. The ``now`` / ``usage_5h`` /
    ``usage_7d`` / ``quota_cache_path`` params are the same
    test-injection seams ``pick_healthy_account`` exposes; production
    passes ``None``.

    Non-Claude launches skip the rotation entirely: provider-backed
    Claude and non-Anthropic harnesses never touch Claude OAuth,
    so there is no credential to rotate and an expired pinned snapshot
    must not block their start
    (sac-harness-credential-gate-ignores-harness-20260928). This is the
    same early-out the restart preflight
    (:func:`_lifecycle._restart_preflight.resolve_successor_credential`)
    and the bind
    (:func:`runtimes._apptainer_auth_bind.credentials_file_bind`)
    already carry, and the three must agree. Available fallback harnesses
    do not activate their credentials until selected for a launch.
    """
    from ..runtimes._apptainer_provider import anthropic_oauth_active
    from ._pick_token import use_free_codex_account, use_free_token_file

    use_free_codex_account(config, log_stream)

    # Only the selected Claude OAuth launch may inspect or rotate this pool.
    if not anthropic_oauth_active(config):
        return

    claude = getattr(config, "claude", None)
    if use_free_token_file(config, log_stream):
        return

    # 1. Account POOL (plural, or the singular treated as a 1-element pool).
    cred_files = list(getattr(claude, "credentials_files", []) or [])
    single = str(getattr(claude, "credentials_file", "") or "").strip()
    pool = cred_files if cred_files else ([single] if single else [])
    if pool:
        _rotate_among_credentials_files(
            config,
            pool,
            log_stream=log_stream,
            now=now,
            usage_5h=usage_5h,
            usage_7d=usage_7d,
            quota_cache_path=quota_cache_path,
        )
        return

    # 2. Named account (legacy CREDS-PHASE1 path).
    pinned = getattr(claude, "account", "") or ""
    if not pinned:
        return  # unpinned agent — host live OAuth, untouched.

    from .._creds import pick_healthy_account, resolve_7d_policy
    from ._quota_evidence import pick_with_quota_evidence

    policy = resolve_7d_policy()

    def _pick(require_quota_evidence: bool) -> str:
        return pick_healthy_account(
            pinned,
            now=now,
            usage_5h=usage_5h,
            usage_7d=usage_7d,
            quota_cache_path=quota_cache_path,
            spread_key=config.name,
            policy=policy,
            require_quota_evidence=require_quota_evidence,
        )

    # Same arming policy as the pool path above — shared, not restated, so the
    # gate can never be armed one way here and another way there.
    picked = pick_with_quota_evidence(
        _pick,
        agent_name=config.name,
        quota_cache_path=quota_cache_path,
        log_stream=log_stream,
    )
    if picked == pinned:
        return  # pinned is healthy — no rotation, no log line.

    config.claude.account = picked
    notice = (
        f"{config.name}: rotated account {pinned} -> {picked} "
        f"(policy={policy}; {pinned} stale, 5h-blocked, or outranked)"
    )
    if log_stream is not None:
        write_stream(f"[sac:creds] {notice}", log_stream)
        return

    from ..cli_pkg._helpers._console import system_msg

    system_msg(notice, style="info")


def _check_spec_source_drift_at_launch(
    config_path: str, agent_name: str, strict_drift: bool | None
) -> None:
    """Prove the spec's authority identity before any runtime side effect.

    This is intentionally fail-closed. Unknown sources, probe failures, dirty
    repositories, non-develop main checkouts, linked feature worktrees and all
    live-branch drift refuse the launch. The non-current forms accepted are
    an immutable detached ``sac-authority`` snapshot validated by exact source,
    commit and spec-blob identity, and a git-managed ``~/.scitex`` home
    (``managed-home`` kind: no origin, clean, spec blob matches HEAD) which
    this function ensures just before proving.
    """
    from .._drift._authority import SpecAuthorityError, validate_spec_authority
    from .._drift._managed_home import ensure_home_managed

    _resolve_strict_drift(strict_drift)  # compatibility input; never a bypass
    try:
        # Ensure-then-validate for specs inside a .scitex tree: the home
        # CONTAINING the spec is adopted (never the process home — root
        # in containers must not adopt root's tree while the operative
        # specs live under /home/user). A spec in a custom repo must
        # never trigger adoption as a launch side effect — that repo is
        # the operator's to commit, and the proof below validates it
        # as-is (live/snapshot rules when it names an origin).
        from .._drift._managed_home import ensure_home_managed, home_for_spec

        spec_home = home_for_spec(config_path)
        if spec_home is not None:
            try:
                ensure_home_managed(
                    home=spec_home,
                    commit_message=f"sac: launch agent {agent_name}",
                )
            except RuntimeError as exc:
                raise SpecAuthorityError(str(exc)) from exc
        validate_spec_authority(config_path)
    except SpecAuthorityError as exc:
        import scitex_logging

        scitex_logging.getLogger(__name__).error(
            "spec authority refused launch for agent %r: %s", agent_name, exc
        )
        raise
    except Exception as exc:
        import scitex_logging

        wrapped = SpecAuthorityError(
            f"spec authority validation failed unexpectedly: "
            f"{type(exc).__name__}: {exc}"
        )
        scitex_logging.getLogger(__name__).error(
            "spec authority refused launch for agent %r: %s", agent_name, wrapped
        )
        raise wrapped from exc
