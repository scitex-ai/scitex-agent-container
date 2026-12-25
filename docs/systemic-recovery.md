# Systemic recovery

Run periodic SAC jobs through one `scitex-dev ecosystem run` supervisor per
host. `scitex-dev ecosystem up --yes` installs that supported supervisor and
retires the managed cron block. It does not restart an already-running
supervisor or retire all historic leaf timers. After checking installed job
discovery and fresh periodic execution receipts, stop/disable duplicate
`scitex-agent-container-{fleet-reconcile,restart-login-expired-agents,
resume-rate-limited-agents}.timer` units. Keep authored unit configuration in
dotfiles and package-owned mechanisms in SAC/Dev, with no external helper.

SAC's provider reads `$SCITEX_DIR/agent-container/jobs-enabled.txt` on every
discovery (default `~/.scitex/agent-container/jobs-enabled.txt`). This is an
allowlist: one local, canonical, or historical `sac.` job name per line;
commas and `#` comments are accepted. An absent file preserves the existing
all-jobs default, an empty file selects no SAC jobs, and `*` selects all.
The nonblank `SAC_JOBS_ENABLED` environment setting takes precedence. An
unknown name, unreadable file, or malformed text refuses SAC job discovery
visibly rather than silently restoring recovery. Other providers are not
filtered by this SAC-owned setting.

For a fleet shutdown or package/spec window, retain all desired maintenance
job names in that file while omitting exactly `fleet-reconcile`,
`restart-login-expired-agents`, and `resume-rate-limited-agents`. An installed
new provider applies file edits on subsequent discovery without killing its
unrelated child services. Installing a new Python wheel requires a new Dev
supervisor process; SIGHUP only repeats discovery with already-imported code.
Do not resume a previously paused supervisor carrying the old provider until
the new process and persistent selection have been verified. In-flight
recovery CLI processes must finish before modifying specs or packages; changing
the allowlist does not cancel a restart already underway.

`move-limited-agents` restarts an agent that is at its usage limit on another
account. It touches only agents whose spec names several accounts, so it may
stay enabled while the three general recovery jobs are paused. Leave it out as
well during a package or spec window, because it restarts agents. The job acts at
the limit only; to move idle agents before it, run its command with
`--move-before-limit` added (see [credentials](credentials.md)).

The five-minute fleet reconciler handles agents with `restart.policy` set to
`always` or `on-failure` whose local session is gone. It respects deliberate
stops, host placement, a thirty-minute debounce, two attempts per rolling
hour, a per-pass cap, and its fleet-blackout refusal. Its ordinary restart
path verifies a usable Hermes successor and workspace ownership before
stopping; conversation, image, and environment reuse stay on that path.

The auth-banner job now declares `--check`. Even old jobs carrying `--apply`
cannot bypass positional/liveness report-only admission. A frozen historical
auth banner can remain on a healthy idle session. Unproven candidates produce
visible `UNOBSERVED` reports and exit 2, without restart attempts, confirmed
auth-failure events, or restart-history writes. Successor credential health
proves that a replacement could run, not that the current session has stalled.

Rate-limit resumption waits for a published reset and verified delivery; it
does not restart during a standing quota wall or select a different model by
default. The existing matcher recognizes Claude quota banners. Hermes native
credential rotation remains Hermes-owned. SAC's Hermes stale-latch observer
recognizes one exact native terminal error and can rebind the same session
only when a gateway health response explicitly proves admission capacity.
That capacity contract is not an external-provider auth or quota probe.

Hermes exposes read-only active-session status, message count, last-active
time, and sequenced terminal events. These are useful recovery inputs but do
not by themselves prove progress on assigned work. A future native recovery
rule needs a durable open, unblocked assignment; unchanged turn/tool evidence
over a bounded window; no user-input/approval pause; and a verified successor.
Unknown telemetry and healthy idle must remain report-only. The existing
`sac listen` card-liveness loop emits alarms for stale open, unblocked cards
every two minutes (fifteen-minute stale threshold); it does not restart them.

Use `~/.scitex/dev/runtime/periodic-executions.jsonl` for execution receipts,
including exit codes and overlapping-run skips. An enabled timer alone does
not prove that recovery ran or that its observations were conclusive.


## Recovery command modes

`agents restart-login-expired` and `agents resume-rate-limited` accept
`--yes`/`-y` as aliases for their existing `--apply`. Existing scheduled and
keepalive callers using `--apply` remain valid; no job cadence, timeout or
admission rule changes. Approval conflicts with `--check` and `--dry-run`.

`--dry-run` prints an unverified argument plan before any recovery pass. It
does not resolve the fleet, capture panes, read histories, record a heartbeat,
restart or resume an agent, or select a successor. Default/`--check` is a
separate observational pass that can record its normal events and heartbeat.
Use the actual pass result and exit status as evidence; an argument plan does
not establish health, quota reset, restart eligibility or successful delivery.

Auth-banner recovery remains report-only under positional/liveness admission,
even with approval. Rate-limit recovery still requires the existing frozen
pane/reset evidence and budgets; `--switch-model` remains an explicit opt-in.
These CLI aliases do not install, enable, resume or stop any supervisor.
