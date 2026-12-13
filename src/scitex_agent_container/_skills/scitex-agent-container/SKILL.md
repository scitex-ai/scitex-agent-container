---
name: scitex-agent-container
description: |
  [WHAT] `spec.yaml` selects Claude, Codex, Hermes or OpenCode in Apptainer; A2A inbound (`POST /v1/turn`), SSH deploy and JSON status.
  [WHEN] Agents, fleets, Hermes profiles, goal_judge/subscription errors, MCP, A2A; `sac agents start`, `scitex-agent-container`, `spec.yaml`.
  [HOW] `pip install scitex-agent-container`; `sac agents start <name>` or `import scitex_agent_container`.
tags: [scitex-agent-container]
primary_interface: cli
interfaces:
  python: 2
  cli: 3
  mcp: 1
  skills: 2
  http: 0
---

# scitex-agent-container

> **Interfaces:** Python ⭐⭐ · CLI ⭐⭐⭐ (primary) · MCP ⭐ · Skills ⭐⭐ · Hook — · HTTP —

Run from `spec.yaml` via Apptainer/SSH; observe with
`sac agents list`/`tail`/`health`.

Claude and direct Codex support TUI/headless; Hermes and OpenCode support
TUI. Authentication is separate from harness selection. OpenAI Agents SDK
has no lifecycle launch adapter; Command Code is unregistered. See
[how-sac-works.md](../../../../docs/how-sac-works.md) for the support matrix.

## What the package ships

| Surface | Location |
|---|---|
| Python API | `scitex_agent_container` (`AgentConfig`, `load_config`, `Registry`; `agent.*`/`peer.*`/`host.*`) |
| CLI | `scitex-agent-container`, `sac` — see [10_cli.md](10_cli.md) |
| MCP | `sac mcp start`; per-agent `to_home/.mcp.json` |
| Config format | v3 `scitex-agent-container/v3` only — v2 rejected |

## Sub-skills

### Onboarding & interfaces
- [01_installation.md](01_installation.md) — pip install + auth + per-host hook
- [02_quick-start.md](02_quick-start.md) — first agent
- [03_python-api.md](03_python-api.md) — Python API
- [04_cli-reference.md](04_cli-reference.md) — CLI reference
- [05_mcp-tools.md](05_mcp-tools.md) — `sac mcp` server + tool inventory
- [06_http-api.md](06_http-api.md) — `POST /v1/turn` wire format (`spec.a2a.port` enables)

### Core
- [01_config-v3.md](01_config-v3.md) — v3 format; dir-as-SSoT
- [02_multiplexer.md](02_multiplexer.md) — vestigial; lead-only tmux wrap
- [03_auto-accept.md](03_auto-accept.md) — modular prompt handlers
- [04_resource-management.md](04_resource-management.md)
- [05_resource-heartbeat.md](05_resource-heartbeat.md)
- [06_env-injection-ports.md](06_env-injection-ports.md) — four env-injection ports
- [07_a2a-protocol.md](07_a2a-protocol.md) — native A2A protocol (`sac a2a serve`)
- [07_a2a-protocol-extension-fields.md](07_a2a-protocol-extension-fields.md) — `x-scitex-agent-container.*` AgentCard fields
- [08_templates.md](08_templates.md) — six pattern templates
- [14_claude-session-state.md](14_claude-session-state.md) — state-dir layout, auth precedence
- [15_claude-session.md](15_claude-session.md) — SDK runner + `POST /v1/turn` inbound
- [16](16_claude-session-migration.md) — historical claude-code→SDK migration
- [17_inbound-turn-endpoint.md](17_inbound-turn-endpoint.md) — `POST /v1/turn` wire format
- [18_full-agent-delegation.md](18_full-agent-delegation.md) — delegate to another *full* agent
- [19](19_full-agent-troubleshooting.md) — stuck-peer recovery + reaper
- [33](33_twin-spawning.md) — context-inheriting twin
- [34](34_spec-is-a-contract-not-state.md)
- [35](35_spec-authority.md)

### Workflows
- [10_cli.md](10_cli.md) — CLI commands and Python API
- [11_remote-deploy.md](11_remote-deploy.md) — SSH deployment, src files, venv
- [12](12_wsl-connectivity.md) — WSL connectivity notes
- [24_image-build.md](24_image-build.md) — Apptainer image builds
- [25_claude-setup-delivery.md](25_claude-setup-delivery.md) — home delivery
- [26_credentials-rotation.md](26_credentials-rotation.md) — OAuth + auth mechanics
- [26_credentials-rotation-host.md](26_credentials-rotation-host.md) — host refresh
- [26-acct](26_credentials-account-selection.md) — boot account pin/picker + 7d policy
- [27_credentials-relogin.md](27_credentials-relogin.md) — re-login and 401 recovery
- [28_credential-refresh.md](28_credential-refresh.md) — refresh creds without restart; agents re-read next turn
- [29_progress-reporting-to-lead.md](29_progress-reporting-to-lead.md) — milestone push via a2a_send
- [30](30_responsiveness-background-work.md) — short turns; long work backgrounded
- [31_worktree-path-safety.md](31_worktree-path-safety.md) — keep worktrees outside `.claude*/`
- [32](32_nested-apptainer-builds.md)

- [50](50_credential-distribution-preview.md) — credential preview
- [51](51_send-preview.md) — send plan
- [52](52_listen-preview.md) — listener preview
- [53](53_sealed-egress-forward.md) — sealed agent -> plain-HTTP model endpoint (`egress.forward`)

### Reference
- [13_observability.md](13_observability.md) — `sac agents status` JSON contract
- [42](42_tui-auth-watchdog.md) — TUI auth detection
- [43](43_tui-auth-watchdog-maintenance.md) — auth matcher maintenance
- [44](44_agent-to-agent-recovery.md) — wedged-peer recovery
- [45](45_agent-to-agent-recovery-tmux.md) — tmux recovery and MCP reconnect
- [46](46_agents-list-auth-cache.md) — persisted auth verdict → `auth-failed` in the fleet view
- [47_hermes-profile-resolution.md](47_hermes-profile-resolution.md) — profiles, project context, skills, judge errors
- [48_model-availability.md](48_model-availability.md) — API preflights, caps, fresh restarts, Say Hi
- [49_subscription-errors.md](49_subscription-errors.md) — entitlement/judge diagnosis and bounded recovery

### Lessons
- [40_troubleshooting.md](40_troubleshooting.md) — troubleshooting
- [40b](40_periodic-drive-consumer.md)
- [41](41_claude-worktree-relocation.md)

## Environment

- [20](20_env-vars.md) — `SCITEX_*` env vars read at runtime
- [21](21_cli-startup-budget.md) — keep `sac --help` < 500 ms via LazyGroup
- [22](22_host-passthrough.md) — `spec.mounts`/`spec.user`/`spec.env`; host fs/git/gh
- [23](23_telegram-integration.md) — Telegram wake contract, token resolution
- [23-rail](23_telegram-rail-verdict.md) — rail up/down/unknown; `validate-telegram`
- [23-1t1p](23_telegram-one-token-one-poller.md) — one token, one consumer

## 30-second start

Follow [02_quick-start.md](02_quick-start.md) for spec placement and first launch.
