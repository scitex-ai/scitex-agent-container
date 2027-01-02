<!-- ---
!-- Timestamp: 2026-06-07 03:00:00
!-- Author: ywatanabe
!-- File: /home/ywatanabe/proj/scitex-agent-container/README.md
!-- --- -->

# SciTeX Agent Container (<code>scitex-agent-container</code>)

<p align="center">
  <a href="https://scitex.ai">
    <img src="docs/scitex-icon-navy-inverted.png" alt="SciTeX" width="80">
  </a>
</p>

<p align="center"><b>Declarative, on-prem-first lifecycle manager for autonomous agent processes.</b></p>

<p align="center">
  One YAML spec → one reproducible, sandboxed, fleet-addressable agent.<br/>
  Runs anywhere Apptainer runs — laptop, HPC node, air-gapped server.
</p>

<p align="center">
  <a href="https://scitex-agent-container.readthedocs.io/">Full Documentation</a> · <code>uv pip install scitex-agent-container[all]</code>
</p>

<!-- scitex-badges:start -->
<p align="center">
  <a href="https://pypi.org/project/scitex-agent-container/"><img src="https://img.shields.io/pypi/v/scitex-agent-container?label=PyPI" alt="PyPI"></a>
  <a href="https://pypi.org/project/scitex-agent-container/"><img src="https://img.shields.io/pypi/pyversions/scitex-agent-container?label=Python" alt="Python"></a>
  <a href="https://github.com/ywatanabe1989/scitex-agent-container/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ywatanabe1989/scitex-agent-container/ci.yml?branch=develop&label=RTD" alt="RTD"></a>
  <a href="https://www.gnu.org/licenses/agpl-3.0"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg?label=License" alt="License"></a>
</p>
<p align="center">
  <a href="https://github.com/ywatanabe1989/scitex-agent-container/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ywatanabe1989/scitex-agent-container/ci.yml?branch=develop&label=Tests" alt="Tests"></a>
  <a href="https://github.com/ywatanabe1989/scitex-agent-container/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ywatanabe1989/scitex-agent-container/ci.yml?branch=develop&label=Install-Check" alt="Install-Check"></a>
  <a href="https://codecov.io/gh/ywatanabe1989/scitex-agent-container"><img src="https://img.shields.io/codecov/c/github/ywatanabe1989/scitex-agent-container/develop?label=CodeCov" alt="CodeCov"></a>
</p>
<!-- scitex-badges:end -->

---

## Why `sac`

| # | What sac gives you                                                                                                                                                                                                                                                                                                                                                                                  |
|---|---|
| 1 | **Declarative agents.** One `spec.yaml` per agent — the file IS the agent (dir-as-SSoT, no hidden state). Reproducible across hosts, version-controlled, diff-reviewable. [`spec-reference.md`](docs/spec-reference.md). |
| 2 | **Rootless Apptainer isolation.** Runs where cloud sandboxes (E2B, Modal, etc.) can't — HPC login nodes, on-prem clusters, fully air-gapped boxes. No root, no daemon, no Docker socket. Hardened by default with `--containall` ([`isolation.md`](docs/isolation.md)). |
| 3 | **Two independent axes, one spec.** sac owns the agent PROCESS; a *harness* owns only the TURN. **Which harness drives the turn** is `spec.harness:` — `anthropic` (default), `codex`, `hermes`, `opencode` or `openai`. **Which endpoint answers it** is the separate `spec.claude.provider:` knob — Anthropic OAuth (default), Codex/ChatGPT via scitex-genai, DeepSeek, MiMo/Xiaomi, or any Anthropic-compatible `base_url`. Swapping the endpoint does not change the harness, and vice versa. The clearest proof the axes are different: `codex` is a legal value of **both**, and it means different things — as a *harness* the Codex agent program runs the loop; as a *provider* Claude Code still drives and Codex only answers. **[What actually starts today →](#which-harnesses-actually-start)**: all except `openai`. [`spec-reference.md`](docs/spec-reference.md). |
| 4 | **Fleet ops out of the box.** A2A push (`POST /v1/turn` per agent, native), health & heartbeat, restart policies, multi-account credential rotation with auto-quota-watch, MCP + CLI + Python surface, cross-host orchestration via `sac fleet`. |
| 5 | **AGPL-3.0.** Research-freedom license — infrastructure stays open, modifications stay shareable. The [Four Freedoms for Scientific Research](#four-freedoms-for-scientific-research) below. |

## Installation

```bash
uv pip install "scitex-agent-container[all]"
```

Or via the SciTeX umbrella: `uv pip install "scitex[agent-container]"` → use as `scitex agent-container ...` (CLI) or `import scitex.agent_container` (Python).

## Quickstart

**Step 1 — Build the base image (one-time, ~5 min)**

```bash
sac image build base
```

**Step 2 — Create agent directories**

```bash
# Each agent lives in its own directory; the directory name is the agent name.
mkdir -p ~/.scitex/agent-container/agents/hello-agent-{1,2}
```

**Step 3 — Write `spec.yaml`** (copy into each agent directory, adjust `startup_prompts`)

```yaml
# ~/.scitex/agent-container/agents/hello-agent-1/spec.yaml
apiVersion: scitex-agent-container/v3
kind: Agent

spec:
  runtime: apptainer

  apptainer:
    image: sac-base

  claude:
    model: haiku
    flags:
      - --dangerously-skip-permissions

  startup_prompts:
    - "Reply with the string 'Hello! I am hello-agent-1' and nothing else."

  health:
    enabled: true
    interval: 60
    method: sdk-alive

  restart:
    policy: never
```

> Or copy the bundled example: `cp -r examples/agents/hello-agent ~/.scitex/agent-container/agents/hello-agent-1`

**Step 4 — Run**

```bash
# Start in foreground (waits for completion)
sac agents start hello-agent-1 hello-agent-2 --foreground

# Check status (fleet view)
sac agents status

# Start in background, send a follow-up turn, tail, stop, delete
sac agents start  hello-agent-1 hello-agent-2
sac agents send --yes   hello-agent-1 "What is 2+2? Reply with just the number."
sac agents tail   hello-agent-1 hello-agent-2 --json
sac agents stop   hello-agent-1 hello-agent-2
sac agents delete hello-agent-1 hello-agent-2 -y
```

### Tutorial

[`examples/`](examples/) walks through the runtime in 15 lessons (image build, sandbox/update/freeze, versioning, run/send/tail, logs/exec, stop/remove, binds, env+user, writing your first spec.yaml, to_home/, A2A endpoint, health+restart, multi-host, debugging). Run them read-only with `bash examples/00_run_all.sh`, or `--apply` to execute the mutating ones. Pre-baked agent specs live in [`examples/agents/`](examples/agents/) (`hello-agent`, `minimal-agent`, `full-agent`, `codex-agent`, `deepseek-agent`, `proxy-agent`).

### Which harnesses actually start

`spec.harness` names the program that drives the agent, and `spec.runtime` how it
runs (`tui`: in a terminal; `headless`: as a service without one):

| `spec.harness`          | `spec.runtime`       | Program                    | `sac agents start`? |
|-------------------------|----------------------|----------------------------|---------------------|
| `anthropic` *(default)* | `tui`, or unset      | Claude Code                | **yes** |
| `anthropic`             | `headless`           | Claude Agent SDK           | **yes** |
| `codex`                 | `tui`, or unset      | Codex                      | **yes** |
| `codex`                 | `headless`           | Codex app server           | **yes** |
| `hermes`                | `tui`                | Hermes                     | **yes** |
| `opencode`              | `tui`                | OpenCode                   | **yes** |
| `openai`                | (none)               | OpenAI Agents SDK          | **no** (refused with a message) |

Each one needs its program in the image, a login or key, and its engine settings:
see [`docs/how-sac-works.md`](docs/how-sac-works.md).

### Models

`spec.claude.model` is the per-agent model knob. Be aware that sac resolves it
to `sonnet` when a spec leaves it empty — for **every** agent, whichever harness
the spec selects. That Anthropic-shaped default is real and not yet unwound by
the harness/runtime/inference layering work.

Anthropic aliases:

| Alias                | Use for                         |
|----------------------|---------------------------------|
| `opus`               | Hardest reasoning; slowest      |
| `sonnet` *(default)* | Balanced capability and speed   |
| `haiku`              | Fast, cheap, light tasks        |

sac hands the alias to Claude Code, which picks the version of that family; append `[1m]` for the 1M-token context window (`opus[1m]`, `sonnet[1m]`). Pin an exact build with a full ID like `claude-opus-4-7` or `claude-haiku-4-5-20251001`.

**A non-Anthropic inference endpoint?** `spec.claude.provider` swaps the
ENDPOINT, not the harness — the Claude-family harness keeps running, pointed
somewhere else. Set `spec.claude.provider: codex` with a GPT model to use the
local scitex-genai ChatGPT-subscription gateway. Other bundled entries are
`deepseek`, `mimo`, and `xiaomi`; a dict `{ base_url: "...", auth_token_env:
"..." }` accepts any Anthropic-compatible endpoint. Under an override the model
id is the endpoint's own (e.g. `deepseek-chat`), so the `claude-*` alias check
relaxes and the table above no longer applies. Codex setup and multi-account
configuration are documented in [`docs/credentials.md`](docs/credentials.md).
See [`examples/agents/deepseek-agent/`](examples/agents/deepseek-agent/) for the
generic provider shape. **[Full harness + model + provider reference →](docs/spec-reference.md)**

## How it works

`sac` materializes a `spec.yaml` into a long-lived, externally addressable agent process — whichever harness drives its turns:

```
  spec.yaml   ─┐
  to_home/    ─┴─→ sac agents start ──→ apptainer instance
                                          │
                                          ▼
                              long-lived harness session (TUI or SDK)
                              │
                              ├── <workdir>  (= spec.workdir, mounted rw)
                              ├── spec.mounts[]  ← host-path allowlist (ro/rw)
                              ├── state-dir  (~/.scitex/agent-container/runtime/<name>/)
                              └─→ POST /v1/turn  (per-agent A2A inbound)
```

**SAC-from-SAC (in-SIF spawn).** An agent running INSIDE an apptainer SIF can spawn a child agent on the **bare host** by calling `sac agents start <child>` as normal — the CLI auto-detects the in-SIF condition (`APPTAINER_CONTAINER`) and POSTs the spawn RPC to the host's `sac listen` instead of trying nested apptainer (which the supported HPC shape forbids). The host re-runs ACL gating, records the parent → child lineage, and shells the real start against the bare host's apptainer. Wiring is automatic: `SAC_LISTEN_BASE_URL` + `SAC_LISTEN_BEARER` are injected at container launch.

**Worktree policy.** Before a new write-capable Claude, Codex, or Hermes task
starts, the host resolves or provisions a deterministic agent-owned linked
worktree, then authorizes it against the bundled in-process policy engine and
fails closed unless its context and generated projections are current and
allowed. Existing
agent work is resumed; dirty authority or conflicting ownership is preserved
and refused. Dry-run/explain show the planned resolution without creating it.
SAC records the returned policy/projection hashes on the incarnation and does
not copy policy rules into hooks, skills, prompts, or docs. See
[`docs/worktree-policy-gate.md`](docs/worktree-policy-gate.md).

**[Full architecture →](docs/how-sac-works.md)** — launch flow, to_home merge rules, A2A inbound, control plane, restart/health.

**[YAML Spec Reference (v3) →](docs/spec-reference.md)** — annotated full example + field table (apiVersion, spec.harness, spec.runtime, spec.apptainer.*, spec.claude.*, a2a, health, restart, provider).

**[Talking to a Running Agent →](docs/talking-to-agents.md)** — three transports (A2A `POST /v1/turn`, `sac agents send`, host-level `sac listen`), when to use which, copy-pasteable curl examples.

In the fleet dashboard, Enter or Ctrl/Command+Enter sends in place from either
composer; Shift+Enter inserts a newline. Messages travel through the authenticated
host listener, so a Docker dashboard can reach host-loopback bridges. An accepted
receipt means completion is pending; the page then asks for up to 15 minutes, while
that agent is shown, and says whether the agent finished, failed or gave no result
yet. A terminal agent reports only that it received the message. Refusals retain the draft; an uncertain
outcome blocks another submission of that same draft until the operator checks
the agent. Dispatch IDs correlate requests; they are not durable cross-worker
delivery deduplication.

The shared SDK filter shows its icon first, `Filter agents with keywords`, and
`Ctrl+K` while idle or `Esc` while focused. Escape clears and leaves the filter.
The pane row uses the remaining shell height with a bottom margin; messages and
details scroll inside it, including the SDK's phone tab layout.

**[Container Isolation →](docs/isolation.md)** — 10 Apptainer-default leak paths + sac's hardened-by-default countermeasures (`--containall` auto-prepended, opt-out via `spec.apptainer.relaxed: true`). The reference for reproducibility claims.

## Configuration and Runtime Directories

**[Full directory reference →](docs/directories.md)** — complete tree, configuration cascade (CLI flag → env var → project config → user config).

**[Hermes profile resolution →](docs/hermes-profile-resolution.md)** — active host/container profiles, project skills, and goal judge troubleshooting; maintained in the shipped SAC skill.

```
~/.scitex/agent-container/
├── agents/<name>/spec.yaml    ← agent definition (SSoT)
├── containers/sac-base.sif    ← built images (gitignored)
└── runtime/<name>/            ← live state: pid, heartbeat, session.jsonl
```

**[Apptainer images →](docs/images.md)** — `base` vs `scitex` layers, sandbox/freeze workflow, version pinning.

### Host listen as a persistent service

`sac listen` is the host's HTTP/JSON control plane (push hub, spawn broker, lead inbox). For long-running deployments install the bundled systemd-user unit so it auto-starts on boot and auto-restarts on crash:

```bash
install -m 0644 scripts/systemd/sac-listen.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now sac-listen.service
journalctl --user -u sac-listen.service -n 50          # logs
curl -s http://127.0.0.1:7878/v1/health                # healthcheck
```

See [`scripts/systemd/README.md`](scripts/systemd/README.md) for the full recipe + the federated-jobs vs hand-maintained-services split.

Authenticated `GET /agents/<name>/status` reads session identity through the
selected runtime's ownership checks. Its additive `session_evidence` field
reports retained identity as observed, absent, or unknown; unknown proof keeps
`session_id` null without hiding independent liveness/activity evidence. Passive
status never activates a Hermes renderer. Optional clarification remains
explicitly unknown when it has not been queried through a passive snapshot.


## Five Interfaces

SAC provides a CLI, Python API, MCP tools, an authenticated host Web API,
and packaged agent skills. The CLI is the primary operator interface; the
Web API is served by `sac listen`, and skills are covered below.

<details open>
<summary><strong>CLI ⭐⭐⭐ (primary)</strong></summary>

<br>

```bash
# Agent lifecycle
sac agents start  <name> [--foreground]   # daemon by default; --foreground streams stdio
                                           # inside a SIF: auto-brokers to host listen
                                           # (no apptainer-in-apptainer needed)
sac agents stop   <name>                  # graceful SIGTERM, escalate to SIGKILL after 5 s
sac agents restart <name>
sac agents delete <name>                  # stop + remove spec dir + runtime dir + registry
sac agents forget <name>        # shared-store bookkeeping cleanup for the
                                           # "agent is gone, only stale rows persist" case
                                           # (no ssh, no signal)
sac agents send --yes   <name> "<prompt>"       # send a follow-up turn to a running session
sac agents status [<name>] [--snapshot] [--priority]   # FLEET-WIDE view if no name;
                                                       # per-agent JSON payload otherwise
sac agents list   [<name>]                # alias of `status` (same renderer)
sac agents list   --host <hostname>       # one host; repeatable, exact match.
                                           # `localhost` is resolved at parse time and
                                           # the header echoes the resolution.
                                           # The fleet view ALWAYS prints a header saying
                                           # which hosts answered and which did not, with
                                           # the reason ("5/6 hosts responded — spartan:
                                           # ssh timed out after 8s"). A host that could
                                           # not be reached is REPORTED, never dropped:
                                           # `agents: []` means an EMPTY fleet only when
                                           # `hosts.responded == hosts.total` in --json.
sac agents health <name>
sac agents tail   <name>                  # render session.jsonl (structured transcript)
sac agents recall <name>                  # human-readable session summary
sac agents check  <name>                  # preflight (validates yaml + probes runtime deps)
sac agents find   <capability>            # search by metadata.labels.capabilities
sac agents list-activity                 # what each agent does now, also outside sac
sac agents send-from-folder [--apply]     # type texts that programs left in a folder
                                           # into agents' windows (docs/wake-from-folder.md)
sac agents validate-wake                  # test that way with two stand-in windows
sac agents list-roles --json              # inspect declared role definitions
sac agents show-auth-status --help        # auth observations and cache behavior
sac agents validate-auth-verdicts --help  # compare auth verdicts with pane layout
sac agents validate-telegram --help       # inspect declared and resolved Telegram rails
sac a2a list-grants --json                 # inspect directional send permissions

# Control plane (HTTP/JSON, loopback-only)
sac listener --bind 127.0.0.1:7878 start --yes  # boot per-host REST API (bearer-auth)
                                           # single-instance flock guard fails loud
                                           # on a duplicate launch (PID + lockfile shown)
sac listener restart --dry-run             # preview arguments; no runtime inspection
sac listener restart --yes                 # approved stop, cleanup, relaunch
sac peer post-turn <to> "<msg>"           # local agent-to-agent message via sac listen
sac peer resolve-url <to>                 # print URL post-turn would target

# A2A protocol (generic, no fleet deps)
sac a2a serve <yamls...>                  # inbound HTTP for non-SDK runtimes
                                           # (apptainer-runtime agents host /v1/turn themselves)
sac a2a doctor <agent>                    # probe AgentCard endpoint
sac a2a grant / revoke / block / unblock / grants

# One command, or one task for an agent, in a closed room (docs/sandbox.md)
sac sandbox exec --image X.sif --run-root DIR --timeout S [--bind SRC:DST:rw] \
    [--egress-allow HOST:443] -- CMD      # no network but the named services, every try
                                          # logged; none of your files or variables
sac sandbox exec-agent NAME --input DIR --prompt-file F --expect OUT --out DIR --timeout S
                                          # result folder plus the evidence of the run

# Image lifecycle
sac image build [base|scitex|proxy|workspace] [--sandbox]
sac image create-sandbox SOURCE --yes                  # SIF → writable sandbox
sac image update  SANDBOX [-p PKG] --yes        # pip install --upgrade
sac image freeze  SANDBOX OUT.sif         # sandbox → SIF
sac image list                            # installed versions
sac image verify-no-secrets IMAGE         # keys, private packages, own addresses?
sac image list-versions [--json]          # versions of the Workspace image
sac image set-verdict VERSION --passed    # its trial went well: make it current
sac image remove-ended-versions --in-use-command CMD [--apply]
sac image list-outdated [IMAGE ...]       # old packages, and which agents use them
sac image switch VERSION [--layer base] --yes   # atomic dual-link flip
sac image rollback [--layer base] --yes         # restore previous layer image
sac image status                          # unified dashboard
sac image show-snapshot [-o env.json]     # generic backend metadata

# Accounts / quota (multi-account rotation)
sac accounts list / save / delete / switch        # stored-credential rotation
sac accounts status                       # one-shot quota snapshot (5h%, 7d%, tier)
sac accounts get-quota                        # this agent's own live quota
sac accounts render-usage-page --out FILE # HTML page: what is left, what was used
sac accounts refresh                      # mint fresh access_token from refresh_token
sac accounts sync-live --yes              # snapshot the active login
sac accounts watch-live                   # watch for refreshed credentials
sac accounts watch-quota                  # auto-rotate when quota threshold hit

# Network / peers
sac host list / add / remove / set / probe / exec / validate
sac host ssh-opts                         # print sac's ssh ControlMaster flags (shell-quoted)
sac host add-peer HOST TOKEN --dry-run --json  # argument-only plan; apply with --yes
sac host remove-peer HOST --yes                # remove a registered bearer
sac host list-peers --json                      # names only
sac host probe-hub                        # WSL → fleet-hub layered connectivity probe

# Fleet (peer-aware multi-agent orchestration)
sac fleet launch  PEER <name>...          # rsync specs to PEER, start each remotely
sac fleet notify  done|blocker|status --summary "..." --yes   # agent→lead push (ADR-0013)
sac fleet validate-specs                  # cross-host spec audit (fails loud on drift)

# Diagnostics / introspection
sac doctor [--fleet]                      # diagnose agent-spec source drift
sac agents start <name>                   # fail-closed source authority (docs/spec-authority.md)
sac doctor --pollers                      # >1 live Telegram poller per bot token?
sac subagent get-state                    # Claude Code Agent-tool subagent state
sac mcp start                             # sac's own MCP server (stdio; --http for HTTP)
sac mcp list-tools --json                 # registered names/descriptions
sac mcp show-tool agent_send --json       # one registered input schema
sac mcp doctor                           # installation/registration checks
sac mcp validate-connections --json       # Claude Code observation; no restart request
sac dev skills list / get                 # bundled agent-facing skills
sac dev skills install [--dry-run]        # → ~/.scitex/skills/agent-container/public/ + Hermes exposure

# Federated scheduled jobs (delegates to scitex-dev ecosystem)
sac dev service list / install / uninstall   # kind=service
sac dev timer list / install / uninstall     # kind=timer
sac dev cron    list / install / uninstall    # kind=cron -> crontab entries

# State db / registry / events
sac store clean / migrate / tick             # sweep + import the instance registry
sac registry register / reconcile         # comms_nodes repair / singleton placement
                                          #   (the directory lives in the shared
                                          #   PostgreSQL store — `sync` removed 2026-08-28)
sac event ingest                          # Claude Code hook event ingestor

# Misc
sac installation boot                     # first-time host bootstrap (venv, PATH, cron)
sac list-python-apis                      # enumerate public Python API
sac --help-recursive                      # full subcommand tree
```

</details>

Lifecycle starts enforce [fail-closed spec authority](docs/spec-authority.md)
in core code: a clean/current `develop` main checkout or an exactly identified
immutable detached snapshot, with no stale-source bypass.

### Agent skills (`sac dev skills`)

```bash
sac dev skills list                        # bundled skill files
sac dev skills get 01_installation         # print one skill
sac dev skills install                     # skills layout + Hermes exposure
sac dev skills install --dry-run           # preview without linking
sac dev skills install --no-hermes-symlink # layout only, skip Hermes exposure
sac dev skills install --dest /tmp/s       # flat symlink into /tmp/s/ instead
```

- **Skills layout:** `~/.scitex/skills/agent-container/public/scitex-agent-container/` —
  `$SCITEX_DIR`-resolved. `sac dev skills install` calls scitex-dev's layout install
  (`scitex-dev dev skills install --package scitex-agent-container`). It links each skill
  into `~/.agents/skills/` (Codex reads that folder), links `~/.claude/skills/` to that,
  and removes its old links in `~/.codex/skills/`. `~/.scitex/dev/skills/` is deprecated.
- **Hermes first:** install exposes the package at `~/.hermes/skills/scitex-agent-container/`
  by default (Hermes is the first-option harness; Claude Code is legacy). Opt out with
  `--no-hermes-symlink`.

<details>
<summary><strong>Python ⭐⭐</strong></summary>

<br>

```python
# Direct import
import scitex_agent_container as sac

cfg = sac.load_config("~/.scitex/agent-container/agents/hello-agent-1/spec.yaml")
sac.validate_config(cfg)
sac.agent.start("hello-agent-1")           # daemon
sac.agent.status("hello-agent-1")          # dict matching `sac agents status --json`
sac.peer.post_turn("hello-agent-1", "What is 2+2?")
```

```python
# Or via the umbrella
import scitex
scitex.agent_container.agent.start("hello-agent-1")
```

See [`docs/spec-reference.md`](docs/spec-reference.md) for `AgentConfig` fields.

</details>

<details>
<summary><strong>MCP ⭐</strong> (sac's own server, and those an agent declares)</summary>

<br>

`sac mcp start` is sac's own MCP server: it offers the lifecycle and messaging commands as tools (`sac mcp list-tools`). Each agent can declare further MCP servers in `spec.mcp_servers`, which are mirrored into `$HOME/.mcp.json` at start, so what an agent may use is part of its YAML spec.

```yaml
spec:
  mcp_servers:
    filesystem:
      command: npx
      args: ["-y", "@modelcontextprotocol/server-filesystem", "/work"]
```

</details>

## Part of SciTeX

`scitex-agent-container` is part of [**SciTeX**](https://scitex.ai). Install via the umbrella with `pip install scitex[agent-container]` to use as `scitex.agent_container` (Python) or `scitex agent-container ...` (CLI).

An external fleet hub can add cross-host message routing, a chatops UI, and a peer registry on top of `sac`. The dependency is one-way — the hub reads sac's on-disk state and published HTTP endpoints; sac never imports it. See **[docs/adr/0008-sac-node-transport-boundary.md](docs/adr/0008-sac-node-transport-boundary.md)** for the transport boundary sac guarantees.

## Four Freedoms for Scientific Research

> Four Freedoms for Scientific Research
>
> 0. The freedom to **run** your research anywhere — your machine, your terms.
> 1. The freedom to **study** how every step works — from raw data to final manuscript.
> 2. The freedom to **redistribute** your workflows, not just your papers.
> 3. The freedom to **modify** any module and share improvements with the community.
>
> AGPL-3.0 — because we believe research infrastructure deserves the same freedoms as the software it runs on.

---

<p align="center">
  <a href="https://scitex.ai" target="_blank"><img src="docs/scitex-icon-navy-inverted.png" alt="SciTeX" width="40"/></a>
</p>

<!-- EOF -->
