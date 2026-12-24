---
description: |
  [TOPIC] v3 Config Format
  [DETAILS] v3 YAML config format — apiVersion scitex-agent-container/v3, dir-as-SSoT (agent name from parent directory, not metadata.name), auto-derived fields, src_*.<ext> file deployment..
tags: [scitex-agent-container-config-v3]
---

# v3 Config Format

## `apiVersion: scitex-agent-container/v3`

The current and only accepted apiVersion. The v3 loader **rejects**:

- `apiVersion: scitex-agent-container/v2` (or earlier) — fails validation with a clear "must be one of ('scitex-agent-container/v3',)" error.
- `metadata.name` field — agent name is derived from the YAML's parent directory (dir-as-SSoT). Including `metadata.name` triggers an error pointing the user at the dir-as-SSoT layout.

### Layout (dir-as-SSoT)

```
<agent-root>/
└── <name>/
    ├── spec.yaml       # ← agent name comes from this directory
    └── to_home/        # optional; auto-discovered next to spec.yaml; mirrors $HOME
        ├── AGENTS.md         # → $HOME/AGENTS.md   (exact projection)
        ├── CLAUDE.md         # → $HOME/CLAUDE.md   (marker-protected)
        ├── .mcp.json         # → $HOME/.mcp.json   (merged with the shared layer)
        ├── .env              # → $HOME/.env        (mode 0600)
        ├── state.md          # → $HOME/state.md    (marker-protected)
        └── .claude/
            ├── hooks/         # → $HOME/.claude/hooks/
            └── skills/        # → $HOME/.claude/skills/
```

`<agent-root>` is one of:
- `~/.scitex/agent-container/agents/`
- Any colon-separated directory in `$SCITEX_AGENT_CONTAINER_YAML_DIRS`

### Minimal example

```yaml
apiVersion: scitex-agent-container/v3
kind: Agent
metadata:
  labels:                 # optional; descriptive only
    role: worker
    machine: local
spec:
  runtime: apptainer      # apptainer (only accepted value)

  claude:
    model: opus[1m]            # v3-realign: moved from top-level spec.model
    flags:
      - --dangerously-skip-permissions
    session: fresh             # fresh (default) | continue | resume  (aliases: new-session/new->fresh, continue-or-new->continue)

  # Skills are file-based in v3: drop SKILL.md trees under
  # to_home/.claude/skills/<id>/ and list ids in metadata.labels.skills.
  # The validator rejects spec.skills.

  health:
    enabled: true
    interval: 60
    method: sdk-alive          # sole supported probe (heartbeat-file/healthz)

  restart:
    policy: on-failure
    max_retries: 3
```

### `spec.claude` fields

| Field | Type | Purpose |
|---|---|---|
| `model` | alias or full ID | `opus` / `sonnet` (default) / `haiku` (+ `[1m]` for 1M context), or a full ID like `claude-opus-4-7`. May also sit at `spec.model` (top level). Abbreviated IDs missing version digits (`claude-opus[1m]`) are rejected at validate-time. |
| `session` | enum | `fresh` (default — independent session, no `-c`) \| `continue` (resume latest for this cwd; TUI `claude -c`) \| `resume` (with `resume_id`). Aliases: `new-session`/`new`→`fresh`, `continue-or-new`→`continue`. An OMITTED field defaults to `fresh` EXCEPT coordinator roles (lead/head/worker/telegrammer/project-maintainer/…), which the loader maps to `continue`. Per-start override: `sac start --continue` / `--fresh`. |
| `resume_id` | string | Explicit session UUID for `session: resume` |
| `continue_max_age_minutes` | int | Only resume if the stored session is newer than N minutes. Hermes defaults to and caps this at 4320 (3 days). |
| `flags[]` | list | Extra flags appended to the `claude` invocation |
| `channels[]` | list | MCP push channels (`server:<name>` / `plugin:<id>@<v>`) |
| `auto_accept` | bool (default `true`) | Auto-confirm TUI permission prompts |
| `account` | string | Pin this agent to a stored OAuth account (`sac accounts` store-name). Credentials are **boot-copied** into the agent state dir, not live-bound. Mutually exclusive with `provider`. See [26_credentials-rotation.md](26_credentials-rotation.md). |
| `provider` | string OR `{ base_url, auth_token_env }` | Point the SDK at any Anthropic-compatible backend. **Canonical:** use a registered name. Paid models use `provider: external-gateway`; the compatibility name `provider: deepseek` resolves to that same neutral SciTeX GenAI egress boundary and never injects `DEEPSEEK_API_KEY` into the container. `provider: mimo` remains direct. SAC resolves the base URL + auth env var name from `config/_provider_registry.py`. **Legacy dict shape** remains accepted: `base_url` endpoint + `auth_token_env` NAME of the host env var holding the key. Mutually exclusive with `account`; relaxes the `claude-*` model-alias check. Auto-injects `ANTHROPIC_MODEL` from `spec.claude.model`. See ADR-0011. |
| `raw_options` | dict | Escape hatch — splatted into `ClaudeAgentOptions(**raw_options)` |

### `spec.engines` — several backends, one picked at start (ADR-0024)

OPTIONAL. A spec that omits it declares its single backend the old way
(`harness` + `spec.claude.model` + `spec.claude.provider`) and is unchanged.

```yaml
spec:
  engines:
    claude:      { harness: anthropic, model: fable[1m], provider: anthropic, default: true }
    qwen38-27b:  { harness: anthropic, model: qwen38-27b, reasoning_effort: low,
                   provider: { base_url: http://127.0.0.1:18772, auth_token_env: QWEN_GATEWAY_API_KEY } }
```

* `sac agents start|restart <name> --engine qwen38-27b` picks one for THAT
  start. START TIME ONLY. Claude Code <-> Codex: the conversation goes along.
* Exactly one entry may set `default: true` (implicit with a single entry);
  two defaults, or two entries with none, are hard load errors naming both.
* An unknown `--engine` key fails loud listing the declared keys. An engine
  that cannot be honoured REFUSES the start naming what was unhonourable.
  **sac never falls back** — not to the default, not to another engine.
* Reachability: STATIC resolution always; a live TCP probe only under
  `--probe-engine` / `SAC_ENGINE_PROBE=1`, where a timeout is "could not
  tell" (loud warning, start proceeds), not a refusal.
* Migration: legacy block alone works silently; both blocks AGREEING are
  accepted; both DISAGREEING is a hard error naming both values.
* `provider.identity_file` (optional, host path, `~` expanded): JSON the
  serving side publishes (model revision, serve job id, ...). A sealed run
  copies it (secret-named keys stripped) + its sha256 into `outcome.json`
  `served_model.identity`, beside the `/models` answer probed at start.
* `provider.omit_request_fields` (optional list): request fields the server
  does not support; the harness never sends them, from the first request
  on, so the server's default applies. Supported: `reasoning_effort`
  (Hermes on an OpenAI chat-completions `base_url`; SAC renders
  `model_overrides.custom.<model>.supports_reasoning: false` and drops the
  goal judge's effort). Any other name, a native `hermes_provider`, a
  `/responses` endpoint, or an engine `reasoning_effort` beside it is a
  load error, never a silent no-op. Use it for e.g. a vLLM model whose
  effort vocabulary rejects Hermes' default `medium` with HTTP 400.

## Auto-derived fields

The v3 loader fills in defaults from the agent name (parent-directory stem):

| Field | Auto-derived value |
|---|---|
| `screen_name` | the agent name itself (used for tmux/screen session) |
| `workdir` | `~/.scitex/agent-container/runtime/workspaces/<name>/` |
| `env.SCITEX_AGENT_CONTAINER_NAME` | `<name>` |
| `env.SCITEX_AGENT_CONTAINER_AGENT` | `<name>` |
| `env.SCITEX_AGENT_CONTAINER_ID` | `<name>` |
| `hooks.pre_start` | a `mkdir -p <workdir>` shim |

You can override any of these by setting them explicitly in the YAML. The auto-derivation is just a bottom layer of the resolution cascade.

## `to_home/` deploy pipeline (ADR-0006)

A sibling directory named `to_home/` (override path with
`spec.to_home:`, default `./to_home`) is materialized into the agent's
container `$HOME` (= `runtime/<name>/home/`) at `sac agents start` time.
Every path under `to_home/` lands at the same relative path under
`$HOME`. `CLAUDE.md` / `state.md` get a marker-protected merge; `AGENTS.md` is
an exact projection; `.env`
gets mode 0600; `.mcp.json` is merged; everything else is a full overwrite. `${VAR}` and
`${metadata.name}` are interpolated in text files. A shared baseline
`to_home/` (`<agents_dir>/_shared/to_home`, override `$SAC_TO_HOME_BASELINE`)
is applied first; the per-agent `to_home/` overlays on top.

| Source | Destination | Mode | Semantics |
|---|---|---|---|
| `to_home/CLAUDE.md` | `$HOME/CLAUDE.md` | 0644 | Marker-protected; preserves user tail past the End marker |
| `to_home/AGENTS.md` | `$HOME/AGENTS.md` | 0644 | Neutral instruction projection; Hermes consumes its verified bytes through `agent.system_prompt` |
| `to_home/.mcp.json` | `$HOME/.mcp.json` | 0644 | Merged with the shared layer; the per-agent value wins, `null` removes a server or key |
| `to_home/.env` | `$HOME/.env` | **0600** | Full overwrite; sourceable by spawned shells |
| `to_home/state.md` | `$HOME/state.md` | 0644 | Marker-protected (handover snapshot) |
| `to_home/.claude/<x>/` | `$HOME/.claude/<x>/` | copy | `hooks/`, `skills/`, `commands/`, `agents/`, … |

The legacy `dot_claude/` layout was removed (ADR-0006). A spec that
still ships a `dot_claude/` dir is rejected with an error pointing at
`to_home/`.

See `06_env-injection-ports.md` for the four distinct env-injection ports and when to use each.

## Migration from v2 → v3

If you have legacy YAMLs:

1. Change `apiVersion: scitex-agent-container/v2` → `apiVersion: scitex-agent-container/v3`.
2. Delete the `metadata.name:` field. The agent name now comes from the parent directory; ensure the YAML lives at `<name>/<name>.yaml`.
3. If your YAML was at a flat path like `~/.scitex/agent-container/agents/foo.yaml`, move it to `~/.scitex/agent-container/agents/foo/foo.yaml`.
4. `sac agents check <new-path>` to confirm it parses (preflight).

## See also

- `08_templates.md` — six minimal pattern templates under `examples/agent-templates/`
- `06_env-injection-ports.md` — yaml.env vs to_home/.mcp.json env vs to_home/.env vs hooks
