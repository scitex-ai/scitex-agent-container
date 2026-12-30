# YAML Spec Reference (v3)

Container + session knobs nest under the engine that interprets them
(`spec.apptainer.*`, `spec.claude.*`). Cross-cutting knobs (workdir,
a2a, health, restart, autonomous, listen, skills, telegram, hooks)
stay at the top level. Every curated block has a `raw_*` escape hatch
— the full underlying surface is always reachable.

> **On the name `spec.claude`.** It is a legacy key name, not a scope
> claim: the block carries the SDK-harness session/model knobs
> generally, and its `provider` sub-key demonstrably configures
> non-Anthropic endpoints. Do not read `spec.claude.*` as "the Claude
> harness only" — and do not confuse `spec.claude.provider` (which
> *inference endpoint* answers) with the top-level `spec.harness`
> (which *agent program* drives the turn). The two axes compose.

The agent name is the parent directory of `spec.yaml` (dir-as-SSoT —
no `metadata.name` field).

## Quick links

- Annotated full example: [`examples/agents/full-agent/spec.yaml`](../examples/agents/full-agent/spec.yaml) — every supported field with inline comments
- Minimal example: [`examples/agents/minimal-agent/spec.yaml`](../examples/agents/minimal-agent/spec.yaml)
- Quickstart with `startup_prompts`: [`examples/agents/hello-agent/spec.yaml`](../examples/agents/hello-agent/spec.yaml)

## Top-level shape

```yaml
apiVersion: scitex-agent-container/v3    # REQUIRED — v1/v2 raise loud validation errors
kind: Agent                              # REQUIRED — Agent | AgentProxy
                                         # (AgentProxy → HTTP forwarder, no SDK;
                                         #  see spec.proxy + examples/agents/proxy-agent)

metadata:
  labels:                                # drives `sac fleet` filters AND the AgentCard
    role: ecosystem-auditor
    team: lab-a
    description: ...                     # → AgentCard.description
    function: audit, git status, ...     # → AgentCard.skills[0].description
    capabilities: audit,health-check     # CSV → AgentCard.skills[0].tags
    cardinality: singleton               # → AgentCard.x-scitex-agent-container.cardinality

spec:
  runtime: apptainer                     # optional; only `apptainer` accepted; empty defaults to `apptainer` (since 2026-05-13)
  workdir: ~/proj                        # mounted rw at /work
  to_home: ./to_home                     # mirrored into the agent $HOME at start (auto-discovers ./to_home; default "./to_home")
  python-venv: auto                      # string or list — fallback chain
  env-file: .env                         # string or list of dotenv paths   (VERIFY: validator currently rejects — must be added to _KNOWN_SPEC_KEYS)
  multiplexer: tmux                      # tmux | screen                    (VERIFY: validator currently rejects — must be added to _KNOWN_SPEC_KEYS)

  apptainer:    { ... }
  claude:       { ... }
  mcp_servers:  { ... }
  health:       { ... }
  restart:      { ... }
  autonomous:   { ... }
  a2a:          { host: 127.0.0.1, port: auto }    # port: auto | <int> | null (disable)
  proxy:        { upstream: https://peer/, trust: untrusted }   # kind: AgentProxy only
  listen:                                # LIST of side-port DECLARATIONS (no binding):
    - { port: 9000, proto: tcp, name: api, owner: app }
    - { proto: unix, path: /tmp/x.sock, name: ipc }
  # NOTE: the host-level `sac listen` server port lives in
  # ~/.scitex/agent-container/config.yaml (listen.port, default 7878),
  # NOT in agent spec.yaml.
  startup:                               # (optional) ready-pattern gating block (todo#291)
    commands: [...]                      # shadows top-level startup_commands when set
    ready_patterns: [...]                # regex strings (or { regex: "..." } dicts)
    ready_idle_ticks: 3
    ready_poll_interval_seconds: 0.5
    ready_timeout_seconds: 60
    on_timeout: capture_and_proceed      # capture_and_proceed | capture_and_fail
  available_harnesses:
    hermes:
      session: { mode: continue, max_age_minutes: 4320 }
      background_review: false
      # run_budget_seconds: 900  # optional; one-shot/eval jobs only
      compression:
        threshold: 0.80
        threshold_tokens: null           # optional absolute trigger cap
        target_ratio: 0.20
        tail_mode: lean
        in_place: true
  comms:
    channels: [server:sac, server:scitex-cards]
    outbound: { siblings: allow, parent: allow }
    inbound: { siblings: allow, parent: allow }
    a2a: { listen: true }
  telegram:     { bot_token_env: ..., allowed_users: [...], auto_connect: true, greeting: ... }
  hooks:        { pre_start: [...], post_start: [...], pre_stop: [...], post_stop: [...] }
  extensions:   { ... }                  # opaque per-deployment dict

  startup_commands:                      # SHELL before claude starts (list of {delay, command} dicts)
    - { delay: 0, command: "echo hi" }
  startup_prompts:  [...]                # TEXT fed to the selected harness as first user msg
  session: continue                      # top-level shortcut overriding spec.claude.session

  host:  gpu-box                         # mutually exclusive: singleton on one peer
  hosts: [laptop, gpu-box, nas]          # OR multi-instance, one per peer
```

## Field reference

### `metadata.labels` → AgentCard fields

> **Note on naming — two "skills" concepts.** A2A's AgentCard has a
> standard top-level `skills[]` array used to *advertise* capabilities
> to peers (id / name / description / tags / examples). Anthropic's
> Claude Code separately uses "skills" for *prompt-fragment* markdown
> files under `<HOME>/.claude/skills/<name>/` that the SDK loads into
> the agent's own context. Both share the English word but live at
> orthogonal layers:
>
> | Layer | Drives | Effect |
> |---|---|---|
> | `metadata.labels.skills` (CSV) | A2A `skills[0].tags` + `x-scitex-agent-container.required_skills` | Advertises capabilities on the card; **no behaviour change inside the agent** |
> | `spec.to_home/.claude/skills/<name>/SKILL.md` (files) | Materialised at `runtime/<name>/home/.claude/skills/` (ADR-0006) and surfaced via `spec.skills.required[]` `@`-imports in the auto-generated CLAUDE.md | Loaded into the agent's prompt by the Claude SDK |
>
> Also note A2A's separate top-level `capabilities` field is for
> *transport* properties (`streaming`, `pushNotifications`, etc.) —
> not a synonym for "what the agent can do". The "can do" surface is
> always `skills[]`.

The AgentCard at `GET /.well-known/agent-card.json` (per-agent sidecar
when `spec.a2a.port` is set) and `GET /agents/<name>/card`
(host-level `sac listen`) is built **entirely** from spec.yaml:

| AgentCard field                       | spec.yaml source                                 |
|---------------------------------------|--------------------------------------------------|
| `name`                                | parent directory of `spec.yaml`                  |
| `description`                         | `metadata.labels.description` (else auto)        |
| `version`                             | `apiVersion`                                     |
| `url`                                 | `<base>/agents/<name>`                        |
| `provider.organization`               | `metadata.labels.team`                           |
| `skills[0].id` / `name`               | `metadata.labels.role`                           |
| `skills[0].description`               | `metadata.labels.function`                       |
| `skills[0].tags`                      | `metadata.labels.capabilities` ∪ `metadata.labels.skills` (both CSV) |
| `x-scitex-agent-container.role_class` | `metadata.labels.role`                           |
| `x-scitex-agent-container.cardinality`| `metadata.labels.cardinality`                    |
| `x-scitex-agent-container.scheduling` | derived from `spec.host` / `spec.hosts`          |
| `x-scitex-agent-container.runtime`    | `spec.runtime`                                   |
| `x-scitex-agent-container.model`      | `spec.claude.model` (v3) / `spec.model` (v2 back-compat) |
| `x-scitex-agent-container.required_skills` | `metadata.labels.skills` (CSV) ∪ legacy `spec.skills.required` |
| `x-scitex-agent-container.multiplexer`| `spec.multiplexer`                               |

### `spec` — top-level

| Field                | Type                       | Description                                                              |
|----------------------|----------------------------|--------------------------------------------------------------------------|
| `runtime`            | `apptainer` (optional)     | Empty/unset defaults to `apptainer`; any other value is rejected. docker/podman were dropped 2026-05-13 |
| `harness`            | `anthropic` (default) \| `openai` \| `codex` | **Which agent SDK runs the session** (NOT the same field as `spec.claude.provider`, which points the *Claude* SDK at an Anthropic-compatible inference gateway — the two axes compose). `openai` runs the agent on the `openai-agents` SDK: at launch sac injects `SAC_OPENAI_API_KEY` + `OPENAI_API_KEY` (resolved host-side, shell export > `$HOME/.env`, `SAC_OPENAI_API_KEY` preferred over `OPENAI_API_KEY`) and forwards `OPENAI_BASE_URL` / `OPENAI_ORG_ID` / `OPENAI_PROJECT_ID` / `SAC_OPENAI_MODEL` when set on the host; NO Anthropic OAuth env or credentials bind is emitted. Fail-loud when no key resolves or when composed with an active `spec.claude.provider` override. **Launch caveat today — read this before choosing a harness:** the registry has four entries (`claude-code-tui`, `claude-agent-sdk`, `openai-agents`, `codex-sdk`) and `spec.harness` accepts three values, but **only `anthropic` can be STARTED**. `openai` and `codex` both load, validate and resolve to their registry entries, and then every lifecycle launch path REFUSES them — loudly, rather than silently launching a Claude runner under a spec that asked for something else. A2A serving uses the `openai_session` executor (`spec.a2a.handler`), which is the working path for the OpenAI SDK meanwhile; there is no equivalent executor for `codex` yet. **`codex` is also a legal `spec.claude.provider` value and means something different there** — as a HARNESS the Codex agent program runs the loop; as a PROVIDER Claude Code still drives and Codex only answers. **Ops-only override:** exporting `SAC_PROVIDER=openai` (or `anthropic`) in the shell that runs `sac agents start` overrides `spec.harness` for every launch from that shell — an operations escape hatch for emergency flips / A/B smoke tests, never a spec surface; unknown values are rejected loudly. (The env var keeps its older `SAC_PROVIDER` name.) |
| `provider`           | *(deprecated alias of `harness`)* | The spelling this field had before it was renamed. **Still honoured** — a spec carrying `provider:` loads unchanged and satisfies the explicit-fields requirement for `harness`; starting such an agent logs a one-line deprecation naming the agent. Writing BOTH keys is fine when they carry the same value; writing both with DIFFERENT values is a hard load error naming both, because a spec that says two things does not say which harness it wants. It was renamed because it never named a provider: it selects which agent PROGRAM drives the loop, while `spec.claude.provider` (unchanged, and still correctly named) selects which inference endpoint answers. |
| `engines`            | mapping `<key>: {harness, model, provider, default, reasoning_effort, max_context_tokens, timeouts, env}` | **SEVERAL declared backends, ONE picked at start.** Optional — a spec that omits it declares its single backend the old way (`harness` + `spec.claude.model` + `spec.claude.provider`) and is unchanged. See **`spec.engines`** below and ADR-0024. |
| `residency`          | `resident` (default) \| `one-shot` | **Does the daemon outlive its work?** (v4 residency axis.) `resident` — the fleet posture — keeps the session daemon alive after a conversation completes, parked awaiting more turns; a turn driver that returns on its own is then a residency VIOLATION (ExitRecord `harness-returned`/`crashed`, non-zero exit). `one-shot` makes a normal completion the PLAN: the mission turn carries `exit_after`, and the daemon exits `0` with ExitRecord reason `oneshot-complete` — for experiment trials and one-off workers. Absence/null defaults to `resident` (the axis postdates the live corpus; the v3→v4 converter materializes the explicit line — requiring it is that later step). Illegal values are rejected loudly naming the closed set. Only runner-hosted harnesses honour it: `one-shot` on the interactive TUI (`runtime: tui`, which has no session daemon) or on `kind: AgentProxy` is refused at validation time. |
| `access`             | `full` (default) \| `capsule` | Host-access posture. `full` (the default; absent → `full`) binds the operator's WHOLE home rw at its canonical path (`/home/<user>:/home/<user>:rw`) so the agent reaches every project + config, and opens `--pwd` at the workdir's **canonical** path (the `/work` alias stays bound for back-compat). The agent's own `$HOME=/home/agent` (credentials / to_home / overlay wiring) is untouched. `capsule` restricts the agent to ONLY the binds explicitly listed in the spec + the `/work` alias (pre-2026-06-19 behaviour) — for leak-prevention agents. |
| `workdir`            | path                       | Mounted rw at the canonical host path **and** the `/work` alias under `access: full`; at `/work` only under `access: capsule` (default: `~/.scitex/agent-container/runtime/agents/<name>/`). `--pwd` is the canonical path (full) or `/work` (capsule). |
| `to_home`            | path                       | Mirrored into the agent's container `$HOME` (= `runtime/<name>/home/`) at start. Every path under `to_home/` lands at the same relative path under `$HOME`. Default `./to_home` — auto-discovers a sibling `to_home/` next to `spec.yaml`. |
| `python-venv`        | string \| list             | Pre-activated for startup_commands; `auto` probes `~/.venv-3.11`, `~/.venv` |
| `env-file`           | string \| list             | dotenv paths sourced at start. **(VERIFY: parsed by the loader but currently rejected by `_validation._KNOWN_SPEC_KEYS` — known parser/validator drift.)** |
| `user`               | `""` \| `"host"` \| `"<uid>:<gid>"` | Container user override; empty = image default. |
| `multiplexer`        | `tmux` \| `screen`         | Long-lived session host (default `tmux`). **(VERIFY: parsed by the loader but currently rejected by `_validation._KNOWN_SPEC_KEYS` — known parser/validator drift.)** |
| `host` / `hosts`     | string / list of strings   | Singleton on one peer / multi-instance one-per-peer (mutually exclusive). `hosts: "all"` = every fleet host. |
| `session`            | string                     | Top-level shortcut overriding `spec.claude.session`; legacy aliases accepted (`continue-or-new`, `new`). |
| `screen.name`        | string                     | Legacy metadata (agent display name in `sac fleet`). Default = agent name. Does NOT drive a multiplexer. |
| `startup_commands[]` | list of `{delay, command}` | Run **before** the harness process starts. Each item is a dict with optional `delay` (int seconds, default 0) and required `command` (string); bare strings are not accepted. |
| `startup_prompts[]`  | list of strings            | Required explicitly; `[]` means no startup turn; no implicit prompt fallback |

### `spec.apptainer` — engine knobs

| Field         | Type                          | Description                                                |
|---------------|-------------------------------|------------------------------------------------------------|
| `image`       | logical name or custom path   | Use `sac-base`, `sac-scitex`, or `sac-proxy` for SAC-owned images. SAC resolves the host-local live link and records the exact immutable path plus SHA-256 in incarnation state. Timestamped and stable-link filesystem paths for SAC-owned images are rejected. An absolute `.sif` path remains valid for a custom image. |
| `overlay`     | path                          | Writable rw layer above the SIF                            |
| `overlay_size` | size string (e.g. `"5G"`, `"500M"`) | When set together with `overlay`, sac auto-creates the overlay image at that path with the given size if it doesn't exist (declarative — no manual `apptainer overlay create` step). Units: M/MB/G/GB only (K/KB rejected). Empty = no auto-create (missing overlay raises a clear FileNotFoundError at launch). |
| `overlay_create_if_missing` | bool (default `true`) | Gate for the auto-create behaviour above. When `false` AND the overlay is missing, sac raises FileNotFoundError without attempting creation (operator must pre-create with `apptainer overlay create`). |
| `memory_max` | size string (default empty = no limit) | Most memory the agent and everything it starts may use, e.g. `"16G"`. The agent starts in a systemd scope of its own with `OOMPolicy=continue` and no swap: beyond the limit the kernel ends the largest process of this agent, and neither the rest of the agent nor other agents. TUI runtime only: a definition with another runtime is refused, and so is `sac sandbox exec-agent`. Any value that is not a string (`false`, `0`, a number without a unit) is refused. The start is refused when systemd for the user does not answer. A limit cannot be added to a running agent; restart it. |
| `launch_guard` | absolute path (default empty = no guard) | Program that starts the agent: called with `run` and the launch command, it checks what this host demands and then becomes that command. When it refuses, no agent starts. TUI runtime only: a definition with another runtime is refused, and so is `sac sandbox exec-agent`. A relative path and any value that is not a string (`false`, `0`, `null`) are refused |
| `tmpfs_size`  | size string (default `"2G"`)  | Minimum free-space guarantee for the container's `/tmp` (and `/var/tmp`). A `--containall` container otherwise gets a 64 MB session tmpfs at `/tmp` that fills mid-run during the full test suite. sac emits `--workdir <scratch_root>/sac/agents/<agent>/apptainer-workdir` to relocate `/tmp` onto the host scratch filesystem and fails loud (`TmpfsSpaceError`) if that filesystem has less than `tmpfs_size` free. Units: M/MB/G/GB only (K/KB rejected). NOT a hard cap (unprivileged apptainer can't size-cap a tmpfs). Set to `""` to opt out (legacy 64 MB tmpfs). Skipped when the operator declares their own `--workdir`/`-W` in `raw_args`. |
| `binds[]`     | `host:container[:ro\|rw]` (or legacy `{src,dst,mode}` dict) | Bind mounts. Source side supports `~` / `$VAR` (sac expands before calling apptainer). Destination MUST be absolute (apptainer rejects relative / `~` / `$VAR`); conventional roots are `/home/agent/...` (D5 canonical HOME), `/srv/`, `/work/`, `/opt/`, `/data/`. The legacy `{src, dst, mode}` dict form is still accepted by the parser and normalized to the string form. |
| `env`         | key-value dict                | Env vars exported into the container                       |
| `container_workdir` | path (default `/work`)  | Working directory inside the container.                    |
| `nv` / `rocm` | bool                          | Forward host NVIDIA / AMD ROCm libs. (DESIGN — mutual exclusion not currently enforced by the parser.) |
| `raw_args[]`  | list of strings               | **Escape hatch** — appended verbatim to `apptainer exec`   |
| `post` / `environment` / `def_file` | string / KV dict / path | Apptainer `%post` shell snippet, `%environment` KV map, and override `.def` path for `apptainer build`. Empty / missing → no build extension. |
| `relaxed`     | bool (default `false`)        | **(DESIGN — not yet implemented in the parser.)** Intent: opt OUT of hardened-by-default isolation. When `false` (default), sac auto-prepends `--containall` / `--cleanenv` / `--writable-tmpfs` / `--home /home/agent`. Set `true` to disable; see [`docs/isolation.md`](isolation.md) + [`docs/adr/0001-isolation-hardening.md`](adr/0001-isolation-hardening.md). TODO: wire into `ApptainerSpec`. |
| `fakeroot`    | bool (default `false`)        | **(DESIGN — not yet implemented in the parser.)** Intent: apptainer `--fakeroot` — uid 0 inside via user-namespace remap; host uid unchanged. D5 preflight detects userns-fakeroot via `/proc/self/uid_map` and accepts uid 0 only when remapped. TODO: wire into `ApptainerSpec`. |
| `nested_build` | bool (default `false`)       | Enable **NESTED** apptainer build/pull from INSIDE the agent container — a solver reproduces a capsule's pinned env itself (pull a published `docker://` image, or build a Dockerfile-derived def whose `%post` runs as root), then `apptainer exec`s it. Binds `/dev/fuse`, masks `/etc/subuid`+`/etc/subgid` (→ root-mapped + `fakeroot`-command build path; the SIF's `newuidmap` is `agent`-owned so plain `--fakeroot` FATALs), and points `APPTAINER_TMPDIR`/`CACHEDIR` at the real-disk `/tmp` (size via `tmpfs_size` — the 2G default is too small for a multi-GB image). Composes with `access: capsule` (adds **no** host-FS bind). Fail-loud if the host lacks `/dev/fuse`. Build-from-Dockerfile needs the base image to contain `/etc/subuid` (every real distro base does; busybox doesn't). Verified 2026-06-20 inside `sac-scitex.sif`. See [`runtimes/_apptainer_nested.py`](../src/scitex_agent_container/runtimes/_apptainer_nested.py). |

### `spec.harness` + `spec.engine` — TWO AXES, TWO LINES

`harness:` names the PROGRAM that runs the loop; `engine:` names the MODEL
ENDPOINT that answers it. They are independent — either flips without touching
the other, in one line — and the fleet-wide default engine lives in one line of
one file. **Full reference, the three worked YAML cases, the precedence, and the
harness × engine refusal table: [harness-and-engine.md](harness-and-engine.md).**

### `spec.engine_when_used_up` — where to go when every account is used up

```yaml
spec:
  engine: claude-opus
  engine_when_used_up: gpt      # empty or absent = never
  engines:
    claude-opus: {harness: claude-code, model: "opus[1m]"}
    gpt:
      harness: codex
      model: gpt-6.1-sol
      subscription: {provider: openai, account: "openai:*"}
```

**With this key the whole conversation of the agent can go to another company:
to OpenAI, which runs Codex.** Name it only for agents whose conversation may go
there.

The key must name a declared engine with `harness: codex`; sac checks that when it
reads the spec. By itself the key changes nothing. It is the permission to go on
with that engine when no account of the agent's own engine can run.

While an agent is on that engine, every start and restart without `--engine` takes it
again. sac keeps this in `runtime/engine-when-used-up/<agent>.json` on the host of
the agent. `--engine KEY` ends it, and so does removing the key from the spec. A
damaged file is reported, and the agent starts on the engine of its spec.
`sac agents check <agent>` prints the engine.

The change itself is made by `sac agents resume-rate-limited --switch-account
--engine-when-used-up`; see [credentials.md](credentials.md). It is not made where
`CODEX_HOME` is exported: sac takes no conversation to or from a folder that may hold
those of others. The report says so.

### `spec.available_harnesses.claude-code.account`

`account` pins a Claude Code harness to one saved Anthropic OAuth account by
its `sac account list` slug. It belongs to the harness that consumes the
credential, not to the legacy `spec.claude` compatibility block:

```yaml
spec:
  harness: claude-code
  available_harnesses:
    claude-code:
      account: scitex-01-scitex-ai
      session: {mode: continue, max_age_minutes: null}
      approval_policy: never
      watchdog:
        enabled: false
        interval: 1.5
        responses: {y_n: "1", y_y_n: "2", waiting: /speak-and-call}
```

The slug must be a non-empty string with no surrounding whitespace. At the
parser boundary SAC folds it into the typed Claude runtime configuration, so
the existing start preflight checks that exact stored-account preference and
the auth bind resolves its snapshot. `account` is rejected on other harness
entries because Codex and Hermes do not consume Claude Code OAuth snapshots.

### `spec.available_harnesses.hermes.max_turns` and `.goals`

Hermes has separate per-response tool-turn and standing-goal continuation
limits. Set both explicitly when a long-running agent needs the same budget:

```yaml
spec:
  engine: opencode-go-muse-spark-1.3-contributor
  available_harnesses:
    hermes:
      session: {mode: continue, max_age_minutes: null}
      max_turns: 99999
      goals:
        max_turns: 99999
        judge_engine: opencode-go-muse-spark-1.3-contributor
  autonomous:
    enabled: true
    max_turns: 99999
```

The two Hermes limits accept positive integers; booleans, strings, null, and
non-positive limits are rejected. Omitted controls preserve the existing
Hermes configuration: unlimited per-response turns and its default goal
budget. SAC's `autonomous.max_turns` separately limits the headless daemon
loop; it does not set either Hermes limit.
`goals.max_turns` supplies the default for newly created goals. Existing
persisted goals retain their own budgets; a profile refresh does not rewrite them.

An explicit `goals.judge_engine` must name the declared selected agent engine.
It is a validation hint only: the emitted goal judge always stays on the
agent lane (`meta-muse-spark-1.3-contributor` via the agent's own provider,
xhigh reasoning) and never follows the live `main` pool, which tracks
whichever vendor is currently serving.
This configures the judge used by an active `/goal`; it does not create a goal
or enable background memory/skill review. The generated runtime Hermes
profile owns these settings and overwrites an authored `to_home/.hermes/config.yaml`.

### `spec.available_harnesses.hermes.failover`

`accounts` maps engine keys to explicit credential environment-name lists.
`engines` is the explicit ordered backup-engine list; omit it or use `[]` to
refuse rather than changing model or provider. A configured slot or a usage
balance is not proof that the selected model is admitted.

`strategy` defaults to `fill_first`. Set `round_robin` to balance a declared
account pool using Hermes' existing selector. It requires `accounts`, refuses
unknown values, and does not discover additional accounts. Aliases of the same
credential retain one pool member. Profile refresh preserves account cooldowns;
exhausted pools retain the normal bounded refusal instead of unpooled fallback.
No strategy change restarts a session or crosses an existing engine/account pin.

### `spec.available_harnesses.<key>.compression` — Hermes only

Hermes context compaction is configured beside the Hermes harness that owns
the behavior. The block is optional; omitting it preserves SAC's current
Hermes defaults: `threshold: 0.80`, `threshold_tokens: null`,
`target_ratio: 0.20`, `tail_mode: lean`, and `in_place: true`.
`threshold_tokens`, when set, is a positive integer absolute cap: Hermes
compacts at the lower of the ratio-derived trigger and this value while the
model's truthful `context_length` remains unchanged. The ratios must satisfy
`0 < target_ratio < threshold < 1`; `tail_mode` is `lean` or `legacy`, and
`in_place` is a boolean.

For agents sharing one engine, derive the absolute trigger from fresh engine
KV capacity rather than adding their independent model windows. SAC's
fail-closed helper reserves 25%, divides the remainder by the sharing agents,
and rounds down to a binary token boundary. Six agents sharing an observed
`max_total_num_tokens: 2180096` therefore use `threshold_tokens: 262144`:
their six triggers total 1,572,864 tokens and leave 607,232 tokens of reserve.
A missing or stale capacity observation is an error. A 524,288-token trigger
is suitable only for a controlled single-agent canary; six such triggers total
3,145,728 and are not a safe fleet steady state.
The derivation helper is intentionally pure and does not rewrite running
agents. An operator or deployment planner must put its `threshold_tokens`
result in each selected Hermes harness block; normal spec loading then carries
that value into the compiled Hermes profile on the next authorized restart.
The same block under Claude Code, Codex, or another harness is rejected rather
than silently ignored. The former top-level `spec.context_management` example
was removed because that tolerated legacy key has no runtime consumer.

### `spec.available_harnesses.hermes.background_review`

This boolean controls Hermes' automatic post-turn review. It defaults to
`false`, so SAC-managed Hermes agents do not silently issue a second request
over the full conversation after completing foreground work. Set it to `true`
only when that extra review traffic is intentional. SAC compiles the value to
Hermes' internal `auxiliary.background_review.enabled` setting.

On 2026-09-12, aligned Hermes and inference-server logs showed an automatic
review replaying about 691,000 tokens while the next foreground turn began on
the same conversation. After the gateway restarted and cancelled the review,
the foreground turn performed a cold prefill and took about 276 seconds. This
field makes that high-cost behavior declared and testable rather than implicit.

### `spec.available_harnesses.hermes.run_budget_seconds`

This optional positive integer gives one Hermes run a wall-clock checkpoint for
one-shot/eval jobs that already have an external deadline. It is unset by
default for agentic SAC sessions, so Hermes runs to completion and does not
receive the 80%-elapsed wrap-up instruction. When explicitly set, SAC compiles
the value to Hermes' internal `agent.run_budget_seconds` setting. This is not a
hard kill and does not trigger context compression; it injects a one-time
wrap-up notice and tightens implicit stale-call timeouts.

SAC separately emits Hermes' `agent.max_turns: none` sentinel for agentic
sessions. This keeps Hermes' own tool loop unbounded while leaving
`spec.autonomous.max_turns` as the independent safety cap for SAC's outer
drive-until loop. One-shot/eval callers can still use Hermes CLI overrides.

### `spec.available_harnesses.hermes.failover`

Failover happens inside the existing Hermes session. Declare account pools by
engine key and an ordered list of backup engines; merely listing an available
engine does not authorize automatic switching to it.

```yaml
available_harnesses:
  hermes:
    failover:
      accounts:
        scitex-free:
          - OPENCODE_GO_API_KEY_1
          - OPENCODE_GO_API_KEY_2
        command-code-muse-spark-1.3-contributor:
          - COMMANDCODE_API_KEY_01
          - COMMANDCODE_API_KEY_02
          - COMMANDCODE_API_KEY_ywatanabe
      engines:
        - command-code-muse-spark-1.3-contributor
```

Each backup must exist in `available_engines` and support the selected Hermes
harness. Unresolved keys, unknown engines, repeated routes, and unused account
pools fail before writing the profile. Keys are deduplicated by value and stored
in owner-only Hermes secret files. Declared pools suppress ordinary environment
seeding so extra aliases cannot become undeclared routes.

Hermes tries accounts in the declared order, staying on a healthy account until
it is exhausted. A usage-cap 429 triggers immediate account failover; transient
429s retain Hermes' bounded retry. Published reset times persist across profile
materialization and restart, including resets days in the future. Once the
primary pool is exhausted, only declared backup engines may run. Account
switches name the selected account in a visible diagnostic and the warning log; provider switches use
Hermes' native fallback notices. Exhausted pools fail with the next reset time
instead of bypassing the pool with an ordinary environment key. When no declared
route can continue, quota failures return immediately with the reset time,
without timed retries, automatic recovery, or an agent restart.

SAC's base-image staging applies the bundled Hermes quota failover patch to the
immutable source pin and records `quota-failover-fail-closed` in
`SAC_LOCAL_PATCHES`. An incompatible source tree fails the build. Rebuild the
base image to deploy it; updating SAC alone does not update a baked image.

Telegram is an edge transport, not a per-agent dependency. Select the CCT
Telegram channel only on the human-facing gateway agent (normally
`scitex-lead`); application agents communicate through Cards, SAC, or A2A.
For each spec that explicitly selects CCT, SAC owns one poller using that
spec's declared token. SAC neither creates nor requires a separate BotFather
token for every agent. Selecting the same Telegram bot in several agent specs
would create competing pollers and is not a supported topology.

A CCT turn is acknowledged only after Hermes proves the exact delivery marker
visible in its native session. The receipt identifies `agent`, `delivery_id`,
and `exchange_id`, so a gateway or web client can report and retry the turn
without an operator watching or attaching to the TUI.

### `spec.engines` — several backends, one picked at start

One spec, several named backends; `--engine <key>` picks one for THAT start.
Full rationale and the four operator answers behind it: **ADR-0024**.

```yaml
spec:
  engines:
    claude:
      harness: anthropic
      model: fable[1m]
      provider: anthropic
      default: true
    qwen38-27b:
      harness: anthropic
      model: qwen38-27b
      provider: { base_url: http://127.0.0.1:18772, auth_token_env: QWEN_GATEWAY_API_KEY }
      reasoning_effort: low
      max_context_tokens: 393216
      timeouts:
        upstream_deadline_seconds: 1800
        client_abandonment_seconds: 1860
```

| Entry field          | Type                                | Description |
|----------------------|-------------------------------------|-------------|
| `harness`            | *(deprecated inside an entry)*      | An entry that states one claims the HARNESS axis, which is the coupling this design removes. Omit it: no value means *inherit the spec's*. Still accepted while the legacy block lives, and still resolved through the SAME harness registry — an engine cannot invent a harness the fleet cannot run. |
| `model`              | same as `spec.claude.model`         | The model id passed to this engine's endpoint. |
| `provider`           | same as `spec.claude.provider`      | Registered NAME or inline `{base_url, auth_token_env}`; validated by the same validator. |
| `default`            | bool                                | **DEPRECATED** — `spec.engine: <key>` says the same thing without making the CHOICE a property of the CHOSEN. Still accepted; removed with the legacy block. While it is accepted, exactly ONE entry may set it: with a single entry it is the default implicitly, and two defaults, or two entries with none, are hard load errors naming the offenders. |
| `reasoning_effort`   | `none`\|`low`\|`medium`\|`high`     | Delivered as `SAC_ENGINE_REASONING_EFFORT`. |
| `service_tier`       | `fast` or omitted                   | Only for a selected Codex harness with an explicit `subscription: {provider: openai, account: openai:<slug>}` engine. Generates `-c service_tier="fast"` independently of reasoning effort; other tiers, harnesses and providers are refused. Omission preserves existing generation. Codex documents `fast` as the request's `priority` tier in its [configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference#service_tier). |
| `max_context_tokens` | positive int                        | Delivered as `SAC_ENGINE_MAX_CONTEXT_TOKENS`. |
| `timeouts`           | mapping                             | Declares the endpoint's `upstream_deadline_seconds` and the later `client_abandonment_seconds` together. The client value must be strictly greater. Hermes maps the latter to both its request and no-output stale deadlines, so slow prefill is not mistaken for a dead provider; a provider that accepts a connection and never responds still fails at that finite bound. Both values are preserved in the incarnation birth certificate. |
| `env`                | mapping                             | Merged OVER `spec.apptainer.env` for this engine only — the escape hatch for a gateway knob sac does not model. |

**Selecting.** `sac agents start|restart <name> --engine <key>`. START TIME
ONLY: nothing rebinds mid-session. An unknown key fails loud listing the
declared keys — it never falls back to the default.

**Refusing.** An engine that cannot be honoured (unregistered provider name,
incomplete inline provider, unset `auth_token_env` on this host, unknown
harness) REFUSES the start, naming the engine, how it was selected, what was
unhonourable, and the fix. sac never falls back to another engine. On
`restart` the refusal fires BEFORE the stop leg, so a rejected `--engine`
leaves the running agent UP rather than stopping it and then declining to
bring it back.

**Reachability.** STATIC resolution runs on every start and is the whole
refusal surface by default — no sockets, so a network blip cannot ground the
fleet. `--probe-engine` (or `SAC_ENGINE_PROBE=1`) adds ONE bounded TCP connect
to the engine's `base_url`; only an ACTIVE connection refusal refuses the
start, while a timeout or DNS failure is reported as "could not tell" with a
LOUD warning and the start proceeds — never silently treated as honourable.

**Not covered yet** (each fails loud rather than dropping the engine):
`--engine` from inside a container (the host-listen broker body carries no
engine field), for an agent that lives on a peer, or with directory /
multi-agent targets.

**Migration.** A spec with only the legacy single-backend block works unchanged
and silently. Both blocks that AGREE are accepted; both that DISAGREE are a
hard load error naming both values. The migration ends when every deployed spec
declares `engines:`, at which point the legacy reading is deleted.

**The sweep that gets there:** `sac agents migrate-engines`. Dry-run by
DEFAULT — it writes nothing and prints a unified diff per spec — with
`--apply` as the deliberate act and `--agent` / `--host` / `--limit` for
batching. Each spec's CURRENT backend becomes ONE named engine, restated
verbatim; `spec.claude.model` and `spec.claude.provider` are EMPTIED (present,
stating nothing — the explicit-spec ruling keeps the keys) while `spec.harness`
stays stated and the entry inherits it. The edit is line surgery, so comments
survive, and it re-parses its own output through `parse_engines`,
`validate_engines` and `legacy_conflict_messages` first. The apply loads every
spec before and after and restores every original unless the effective backend
is unchanged. Precedence, the worked YAML cases and the harness × engine
refusal table: [`harness-and-engine.md`](harness-and-engine.md).

**What it deliberately does NOT write:** no per-entry `harness:` (that claims
the HARNESS axis); no `default: true` (a spec-local default OUTRANKS the fleet
library — `engine: <key>` at the top of `spec:` is the one-line pin); and no
copied `qwen38-27b`, which lives once in the tracked
[fleet library](../.scitex/agent-container/engines.yaml), deployed to
`$SCITEX_DIR/agent-container/engines.yaml` (`$SAC_ENGINES_FILE` unset,
`$SCITEX_DIR` at its documented `~/.scitex` default) and reached with `--engine
qwen38-27b`. Its ADDRESS stays in
[`_qwen_gateway.py`](../src/scitex_agent_container/config/_qwen_gateway.py) as
`provider: qwen-gateway`, overridable per host with `$SAC_QWEN_GATEWAY_URL`.

**A version floor, enforced at plan time.** A sac older than 2026-09-03
(commit `0d61e077`) does not ignore an unknown `engines:` key — it REJECTS the
spec. Measured by running that commit's PARENT validator over a real fleet
spec: 0 errors without the block, exactly one with it
(`Unknown spec field 'engines'`). So writing the block into a spec pinned on
such a host stops that agent starting, at a validator on a machine nobody is
watching. The sweep therefore REFUSES those specs by name BEFORE the write,
against a recorded roster of measured hosts in
[`_maintenance/_engines_floor.py`](../src/scitex_agent_container/_maintenance/_engines_floor.py)
— measured by FIX PRESENCE (is `apply_default_engine` in that host's own
`config/_engine_types.py`), not by a version string. It **fails closed**: a
host absent from the roster is refused, never assumed capable, and so is a
spec that names no host at all. `--host-supports-engines HOST` (repeatable)
lifts the floor for a machine you have checked yourself, and the claim is
recorded in `engine_floor_overrides` in `--json`. A floor refusal is a NAMED
refusal like any other: it does not fail the exit code and does not make the
plan unsafe to apply — it just means those specs are not written.

**Where it writes, and how a batch advances.** The root is `--root DIR`, else
`$SCITEX_AGENT_CONTAINER_AGENTS_DIR`, else EVERY user-scope root the rest of
the CLI resolves (`sac agents find` / `sac agents start` share that resolver),
de-duplicated by agent name with the earlier root winning. The old default
read a different env var and landed on `$HOME/.scitex/agent-container/agents`,
which inside a container is the container's own home — measured, one spec
beside the fleet's 123, reported as a finished sweep. Every report names the
roots it searched (`roots` in `--json`); pass `--root` to
sweep the git-tracked tree instead. `--limit N` caps what is WRITTEN, not what is
examined: already-migrated and refused specs do not consume the cap, so running
the same command again takes the NEXT N and the specs past the cap are reported
as `held_back` rather than dropped. `--host` reads each spec to decide, and one
it cannot read is KEPT so it reaches the plan as `unreadable` — a filter that
excluded it would be the flag that disables the guard blocking an unsafe apply.
In `--json`, `migration_complete` is the answer to "is the sweep finished"; the
exit code is not, because a run that wrote nothing because every spec was
refused also exits 0.

**Preflight, three-valued:** `sac agents migrate-engines --preflight` names
what the gateway did rather than returning a boolean —
`reachable-but-unauthorized` (a 401 proves something is listening and
demanding a key), `connection-refused` (the one definite negative), or
`name-does-not-resolve` (undetermined: `curl` prints `000` for a hostname
typo and for a dead host alike). The spelling that resolves fleet-wide is
`scitex-compute-04`; `compute-04` and `compute-04-lan` do not.

### `spec.claude` — SDK knobs

| Field                       | Type                                  | Description                                                       |
|-----------------------------|---------------------------------------|-------------------------------------------------------------------|
| `model`                     | alias or full ID (default `sonnet`)   | The model this agent's turns run on. Without a `provider` override it is a Claude model — see **Available models** below. WITH one it is the override endpoint's own id (e.g. `deepseek-chat`, `gpt-5.6-sol`) and the `claude-*` alias check relaxes. **The `sonnet` default is applied to every agent regardless of harness** — an Anthropic-shaped default the harness/runtime/inference layering work has not yet unwound. |
| `account`                   | string                                | Pin this agent to a stored OAuth account (`sac accounts` store-name). Mutually exclusive with `provider`. |
| `provider`                  | `{ base_url, auth_token_env }`        | Point the SDK session at any Anthropic-compatible endpoint (e.g. DeepSeek). `base_url` is the endpoint; `auth_token_env` is the NAME of the host env var holding the key (never the key). Mutually exclusive with `account`; relaxes the `claude-*` model-alias check. See ADR-0011. |
| `session`                   | `continue` \| `new-session` \| `resume`| Session strategy (default `continue` — safe fallback). Legacy aliases `continue-or-new`, `new` accepted |
| `resume_id`                 | string                                | Explicit session UUID for `session: resume`                       |
| `continue_max_age_minutes`  | int                                   | Only resume if the stored session is newer than N minutes. Hermes defaults to and caps this at 4320 (3 days). |
| `flags[]`                   | list of strings                       | Extra flags appended to `claude` invocation                       |
| `auto_accept`               | bool (default `True`)                 | Auto-confirm permission prompts in the TUI                        |
| `raw_options`               | dict                                  | **Escape hatch** — splatted into `ClaudeAgentOptions(**raw_options)` |

### `spec.comms` — harness-neutral communication

`spec.comms.channels` declares inbound communication adapters once for the
agent. The selected harness does not own this list. SAC adapts the same
declaration to Claude Code, Hermes, or Codex while preserving the same durable
SAC/Cards identity and exchange ledger.

```yaml
spec:
  comms:
    channels:
      - server:sac
      - server:scitex-cards
    outbound: { siblings: allow, parent: allow }
    inbound: { siblings: allow, parent: allow }
    a2a: { listen: true }
```

With `available_harnesses`, a `channels` key inside a harness entry is rejected
with a relocation hint. Older direct `spec.claude.channels` specs remain
readable only for the fleet migration window; new specs must use
`spec.comms.channels`.

#### Available models (`spec.claude.model`)

sac validates `model` at YAML-load time, then hands it to the Claude Code
SDK (`claude --model`), which resolves the value to a concrete model. Two
shapes are accepted:

**1. Bare alias** — recommended; auto-tracks the latest version of that family:

| Alias               | Resolves to (current, 2026-05)        | When to use                         |
|---------------------|---------------------------------------|-------------------------------------|
| `opus`              | Claude Opus 4.7                        | Most capable; heaviest / slowest    |
| `sonnet`            | Claude Sonnet 4.6 — **default**        | Balanced capability and speed       |
| `haiku`             | Claude Haiku 4.5                       | Fastest, cheapest; light tasks      |
| `inherit` / `default` | SDK / host default                  | Don't pin a family explicitly       |

Append `[1m]` for the 1M-token context window where the model offers it —
e.g. `opus[1m]`, `sonnet[1m]`.

**2. Full versioned ID** — pins one exact model, no auto-tracking:
`claude-<family>-N-M[-<date>][[ctx]]`, e.g. `claude-opus-4-7`,
`claude-opus-4-7[1m]`, `claude-sonnet-4-6`, `claude-haiku-4-5-20251001`.

Abbreviated forms missing the version digits (e.g. `claude-opus[1m]`) are
**rejected at validate-time** — they pass the YAML loader but the SDK
silently returns zero tokens (no API call), so the agent looks hung. The
pinned regex catches this early.

> Under a `provider` override (e.g. DeepSeek) the `claude-*` alias check
> is relaxed — use the provider's own model names instead.

### `spec.health` / `spec.restart` / `spec.watchdog` / `spec.autonomous`

| Field                       | Description                                                                              |
|-----------------------------|------------------------------------------------------------------------------------------|
| `health.enabled`            | bool — enable periodic liveness probe                                                    |
| `health.interval`           | seconds between probes                                                                   |
| `health.timeout`            | per-probe timeout                                                                        |
| `health.method`             | `sdk-alive` (only value accepted by the validator). NOTE: the parser default is the legacy string `multiplexer-alive`; with the validator pin in place, any explicit value other than `sdk-alive` is rejected at load time. |
| `autonomous.idle_kick_after_s` | int seconds — nudge cadence when no tool activity (default 120)                       |
| `restart.policy`            | `never` \| `on-failure` \| `always`                                                      |
| `restart.max_retries`       | int                                                                                      |
| `restart.backoff.initial`   | seconds before first retry                                                               |
| `restart.backoff.max`       | cap on backoff                                                                           |
| `restart.backoff.multiplier`| exponential factor                                                                       |
| `watchdog.enabled`          | parsed for back-compat; lifecycle managed via hooks                                      |
| `autonomous.enabled`        | drive turns until `drive_until` token or `max_turns`                                     |
| `autonomous.drive_until`    | string token the agent prints when done (default `DONE`)                                 |
| `autonomous.max_turns`      | int                                                                                      |
| `autonomous.kick_text`      | nudge sent when the agent pauses                                                         |

### `spec.a2a` / `spec.listen` — network endpoints

| Field        | Description                                                                          |
|--------------|--------------------------------------------------------------------------------------|
| `a2a.host`   | Bind interface for the per-agent A2A sidecar (default `127.0.0.1`).                  |
| `a2a.port`   | `auto` (default) — sac claims a free port from `~/.scitex/agent-container/config.yaml`'s `a2a.port_range` (default 19000-19999), persists it in the shared PostgreSQL store, and surfaces it via `sac agents list`. Set an explicit int (e.g. `7901`) to pin for a stable external URL. Set `null` to disable the sidecar entirely. **Most operators never touch this** — auto is the right default. |
| `listen[]`   | LIST of side-port DECLARATIONS (NOT a single port override). Each item: `{port, proto, path, name, owner}`. `proto`: `tcp` (default) / `udp` / `unix`. Entries that fail validation (`tcp`/`udp` needs `port>0`; `unix` needs `path`) are silently dropped. **The container does NOT bind these — declarations only**, surfaced on the AgentCard for peers. The host-level `sac listen` server port (default 7878) is configured in `~/.scitex/agent-container/config.yaml` under `listen.port`, NOT here. |

The per-agent sidecar binds the **same URL shape** as `sac listen`
(`/agents/<name>/{turn,send,card}`, `/v1/a2a/agents/<name>/...`,
`/.well-known/agent-card.json`, `/health`), so the same client code
works against either transport. Per-agent ports are an internal IPC
mechanism between `sac listen` and the runner (different processes);
clients reach every agent through the **one stable host port** at
`sac listen` (default `:7878`).

The AgentCard's `url` field advertises the **sac listen** URL
(`http://127.0.0.1:7878/agents/<name>`) regardless of which
endpoint served the card, so external A2A clients caching the card
get a URL that survives per-agent port churn.

### `spec.lineage` / `spec.delegation` — child-agent policy

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `lineage.may_spawn` | bool | `true` | Permission for the agent to create children. For Hermes, `false` removes the `delegation` toolset and therefore `delegate_task`. |
| `delegation.max_concurrent_children` | int 1–8 | `2` | Per-parent parallel child cap. The cap is authored independently of the harness and engine. |
| `delegation.worktree_isolation` | bool | `true` | Ask a supporting harness to put child work in separate Git worktrees. Hermes 0.21.1 honors this only for Git workspaces on its local terminal backend. |

SAC's Hermes adapter fixes delegation depth at one, so children are leaves and
cannot multiply the configured width. Worktree isolation does not create a new
container or isolate databases, credentials, and other shared services.
Parallel writers must own distinct Cards and branches/worktrees.

### `spec.host_programs` — which host programs the agent may start

An agent in the group `developer`, `researcher` or `privileged` can start any
host command through `host_exec_local` (`POST /v1/host_exec`). This optional
list narrows that to named programs:

```yaml
spec:
  host_programs:
    - [bash, /home/me/bin/send.sh]
    - [python3, /home/me/bin/anywhere.py]
```

| Written | Meaning |
|---------|---------|
| field absent | no narrowing: the group alone decides |
| `host_programs: []` | no host command at all |
| a list | only these programs; an agent without an eligible group still gets nothing |
| `host_programs:` without a value | an error |

**Matching.** A request is permitted when its `argv` begins with exactly the
elements of one entry; what follows are the program's own arguments. `bash
/home/me/bin/../bin/send.sh` or `/bin/bash /home/me/bin/send.sh` do not match
the first entry above. Links are not resolved.

**With a list in force `cwd` and `env` are refused**, whatever they contain:
both can change what a permitted program does (`PATH`, `BASH_ENV`,
`PYTHONPATH`, a `.git/config` in the start folder). Use absolute paths in
`argv`, or set the environment inside the script.

**What an entry may look like.** `sac agents check` and every start refuse:

- a shell or interpreter (`bash`, `python3`, `node`, `awk` …) unless the next
  element is the absolute path of one script; so no `-c`, `-m` or other option;
- programs that run any command given to them (`env`, `ssh`, `sudo`, `xargs`,
  `systemd-run`, `timeout`, `docker`, `uv` …), with any arguments; put such a
  call into a script and name the script;
- an empty entry, relative paths, `~`, `..`, and paths not in plain form.

These name lists catch mistakes and are not complete. `git`, `make`, `find`,
`tar` or `sac` can start other programs too; name a script instead.

**From spec to listener.** The list takes the way of the groups: the listener
reads `spec.yaml` in the fleet's agent folders at each request, so an edit
counts at once. Where it has no such file it uses the policy row written at
agent start or by `sac agents refresh-acl`. If the spec cannot be read, the
list is invalid, or there is neither spec nor row, the call is refused.

**A refusal** is HTTP 403, names the field and the permitted programs, and
leaves one line with `refused` in `runtime/logs/host_exec.log`.

**What it does not protect against.** It prevents mistakes; it is no wall
against an attacker.

- An agent that can write its own `spec.yaml`, a permitted script, or a folder
  or link on the script's path can change what runs. An agent with the user's
  home folder mounted writable can do all of that. Mount them read-only.
- Names are taken as sent unless `listen.require_agent_tokens` is on (see `config.yaml`
  below). Each call that only names its agent is in the log as `identity: claimed`. A
  token that is sent but not recognised is always refused.
- Only `POST /v1/host_exec` is covered, and so the MCP tool `host_exec_local`
  and sac's own commands that use it (`sac agents relocate`, the time limit of
  `sac agents fork --ttl`), which are refused for such an agent. NOT covered:
  - starting, restarting, stopping or deleting agents (`/agents…`). The spec of
    a new agent can name host commands in `hooks` and need not have a list.
    `lineage.may_spawn: false` closes this only for requests that carry the agent's
    token or name the caller;
  - messages to other agents, which may run host commands themselves;
  - `sac host exec` and `ssh` from inside the container, if it has SSH keys;
  - `sac` started on the host itself, where nobody is asked.
- Arguments after the listed elements are not checked.

### `~/.scitex/agent-container/config.yaml`

Host-wide sac configuration. All keys optional; defaults shown.

```yaml
listen:
  host: 127.0.0.1        # bind interface for sac listen (loopback only)
  port: 7878             # host control-plane port
  require_agent_tokens: false  # true: a request that acts on an agent must prove who asks

a2a:
  port_range: [19000, 19999]   # range the auto-allocator picks from
```

**`listen.require_agent_tokens`** — who asks `sac listen`:

- `false` (default): names are taken as sent unless `listen.require_agent_tokens` is
  on. A request with the host-wide key alone counts as the operator's or, if it has a
  `caller` field, as that agent's. An agent's own token, when it is sent, decides.
- `true`: starting, restarting, deleting, reading the transcript of, and sending to an
  agent (`/agents…`), replacing its definition, and `POST /v1/host_exec` need an agent
  token or the operator token. Otherwise the answer is 403 and says what to do.

An agent gets its token at its start; agents started by an older version have none.
Restart them all before you set this to `true`. The listener reads the setting at each
request and says at its start which rule holds.

The operator token is in `.operator-token/token` in the runtime folder
(`~/.scitex/agent-container/runtime`), for the owner only. `sac listen` writes it at its
start. The `sac` command on the host sends it by itself, to a listener on the same host;
if it cannot read the file, it stops and says so. To change the token, delete the file and
restart the listener. sac puts it into no container.

What this does not cover:

- An agent whose spec mounts the runtime folder or the whole home folder, or that may
  run host commands, can read the operator token.
- An agent that starts an agent without a recorded creator is recorded as its creator,
  and a creator may replace the definition.
- Messages to an agent's inbox (`message:send`, `/v1/notify`), handshakes, the
  message permissions (`/v1/acl/…`), and the lists, status and exchanges that only
  read: these go by the host-wide key.
- The fleet page and other programs that send only the host-wide key: with `true` they
  can no longer start, stop, restart, read or send. Neither can a listener that
  `sac agents start --broker-self` starts inside a container.

### Skills

`spec.skills` was **removed in v3** — skills now live under
`to_home/.claude/skills/` (a sibling directory next to `spec.yaml`,
materialized into the agent's `$HOME` at start).

For AgentCard publication, declare the skill IDs via
`metadata.labels.skills` as a CSV (e.g. `skills: "scitex-dev, gh-cli, git"`).
The list ends up in the card's `skills[0].tags` (unioned with
`metadata.labels.capabilities`) and `x-scitex-agent-container.required_skills`.

### `spec.mcp_servers`

A dict-of-dicts merged into `<workdir>/.mcp.json` at start. Mirrors
the `.mcp.json` shape directly. Use this OR drop a `.mcp.json` into
`to_home/` (lands at `$HOME/.mcp.json`).

SAC makes the agent's `spec.env` durable in every stdio entry: it bakes
the values into each entry's `env` block of `.mcp.json` (Claude Code,
Codex, OpenCode and the SDK runner read that file), and the Hermes profile
also refills store/identity names (`SCITEX_STORE_DSN`, `PGUSER`, ...)
from the launch env. An entry that ends up with a PostgreSQL DSN gets a
SAC-generated `PGPASSFILE`, and the launch is refused unless a host
`.pgpass` row backs the project role.

One optional SAC-only key per entry controls that inheritance. It is
validated at load and never written to the harness's own MCP config:

| `inherit_env` | The entry receives |
|---------------|--------------------|
| `true` (default) | its own `env` + all of `spec.env` (unchanged behaviour) |
| `false` | ONLY its own `env`: no spec-env bake, no launch-env refill, no SAC-generated `PGPASSFILE` / pgpass materialization |
| `[NAME, ...]` | its own `env` + only the listed spec/launch env names |

Any other value (a string, a number, a list with an empty or non-string
item) is refused. The PostgreSQL credential check applies per entry, only
to entries whose final env carries a DSN, so a store-free server can run in
an agent whose `spec.env` has `SCITEX_STORE_DSN`:

```yaml
spec:
  env:
    SCITEX_STORE_DSN: postgresql://db.example:5432/scitex
  mcp_servers:
    review:                       # reads one local report, needs no store
      command: scitex-live-paper
      args: [mcp, start]
      inherit_env: false
      env: {REPORT: /work/evidence-report.json}
```

A DSN that a `false` entry declares itself must bring its own `PGUSER` and
`PGPASSFILE`. `sac agents explain <name>` lists, per entry, its
`inherit_env` mode and the env NAMES it receives (never values).
`inherit_env` controls what SAC writes into the entry; a harness may still
pass its own process env to a server's first spawn.

### `spec.telegram` / `spec.hooks` / `spec.extensions`

| Field                  | Description                                                                |
|------------------------|----------------------------------------------------------------------------|
| `telegram.bot_token_env`| Env var name holding the bot token (default `SCITEX_AGENT_CONTAINER_TELEGRAM_BOT_TOKEN`) |
| `telegram.allowed_users`| List of Telegram user IDs (strings) allowed to talk to this bridge        |
| `telegram.auto_connect`| bool (default `true`) — auto-attach the bridge at agent start              |
| `telegram.greeting`    | Optional greeting string posted on connect                                 |
| `hooks.pre_start[]`    | Shell commands before `apptainer exec` (a `mkdir -p <workdir>/.claude` is auto-prepended) |
| `hooks.post_start[]`   | Shell commands after the runner reports ready                              |
| `hooks.pre_stop[]`     | Shell commands before SIGTERM                                              |
| `hooks.post_stop[]`    | Shell commands after the runner exits                                      |
| `extensions`           | Opaque dict — read by downstream tooling (priority, owner, etc.)           |

## Lifetime / session selection

Default = long-lived + safe-fallback session continue. The `sac
agents start` CLI overrides at start time:

```bash
sac agents start <name> --one-shot                 # exits after first startup_prompt
sac agents start <name> --session continue         # default (try continue, fall back to fresh)
sac agents start <name> --session new-session      # force fresh
sac agents start <name> --resume <sid>             # implies --session resume
```

CLI flags ALWAYS override the YAML — one-direction precedence so a
per-invocation tweak doesn't mutate the persistent default.

## `kind: AgentProxy` — HTTP forwarder agents

A proxy agent forwards `POST /v1/turn` to an **external A2A
endpoint** instead of running an agent session in-process.
There is no SDK in the container; the runner is a thin Starlette
forwarder (image: `sac-proxy.sif`, lighter than `sac-scitex.sif` —
no Python ML stack).

Authoring contract:

- `kind: AgentProxy` (instead of `kind: Agent`).
- `spec.proxy` is **REQUIRED**.
- `spec.claude`, `spec.startup_prompts`, `spec.startup_commands` are
  rejected at validation time (no SDK to configure / prompt).
- `spec.a2a.port` works the same — that's the port operators POST to.

### `spec.proxy` reference

| Field           | Type              | Default       | Notes                                                                                  |
|-----------------|-------------------|---------------|----------------------------------------------------------------------------------------|
| `upstream`      | string (REQUIRED) | —             | Full URL to the upstream A2A endpoint (must start with `http://` or `https://`).        |
| `trust`         | enum              | `untrusted`   | `untrusted` / `local-mesh` / `trusted`. Advisory — surfaced on our AgentCard.           |
| `redact`        | list[str]         | `[]`          | Substring tokens; any inbound `text` containing one is refused HTTP 400 before forward. |
| `timeout_s`     | float > 0         | `30.0`        | Per-turn upstream HTTP timeout. Longer forwards return HTTP 504 to the caller.          |

### Security notes

- Proxy is HTTP-only — no mTLS in the MVP (the `trusted` level is
  reserved for future work).
- Default trust is `untrusted`; operators must opt in to anything
  more permissive.
- Egress lockdown is application-layer: a 3xx redirect from upstream
  to a *different* host is rejected with HTTP 502. The MVP does
  not enforce an apptainer `--net` policy.
- Runs in `sac-proxy.sif` — see `containers/sac-proxy.def`.

See [`examples/agents/proxy-agent/spec.yaml`](../examples/agents/proxy-agent/spec.yaml)
for a complete minimal example.

## Examples

Copy from [`examples/agents/`](../examples/agents/):

- [`full-agent/`](../examples/agents/full-agent/) — annotated spec exercising every supported field (plus `to_home/` layout)
- [`minimal-agent/`](../examples/agents/minimal-agent/) — bare minimum, no `to_home`
- [`hello-agent/`](../examples/agents/hello-agent/) — quickstart with `startup_prompts`
- [`proxy-agent/`](../examples/agents/proxy-agent/) — `kind: AgentProxy` forwarder example
