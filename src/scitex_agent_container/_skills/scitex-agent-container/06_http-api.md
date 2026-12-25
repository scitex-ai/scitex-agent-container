---
description: |
  [TOPIC] HTTP surface — `POST /v1/turn` inbound endpoint
  [DETAILS] Wire format, semantics, ssh-as-transport for remote agents, error codes. The full reference (curl examples, comparison vs legacy A2A sidecar, implementation files, SAC_RUNNER_PREFIX hook) lives in 17_inbound-turn-endpoint.md.
tags: [scitex-agent-container-http-api]
---

# HTTP API

Sac ships these HTTP routes per agent (when `spec.a2a.port` is set):

| Method + Path | Purpose |
|---|---|
| `POST /v1/turn` | Send one user turn to the runner's persistent SDK conversation; receive a receipt. Serial — turns queue. |
| `GET /v1/exchanges/<id>` | Delivery status and, for headless agents, the turn's state and reply. |
| `GET /health` | Liveness probe → `{"status": "ok"}`. |

## Wire format

```bash
# Local agent
curl -sX POST http://127.0.0.1:18888/v1/turn \
  -H 'Content-Type: application/json' \
  -d '{"text": "your message", "exit_after": false}'
# 202 Accepted → {"exchange_id": "xch_...", "receipt": {"state": "pending", "final": false}, ...}

curl -s http://127.0.0.1:18888/v1/exchanges/xch_...
# 200 OK → {"receipt": {"state": "delivered", "final": true}, ...,
#           "turn": {"state": "completed", "text": "...", "session_id": "..."}}
```

`receipt` and `status_code` are about delivery; `turn` is about the run
(`running`, `completed` with `text`, `failed` with `error`). The runner keeps
exchanges in memory, so they are gone after a restart; `session.jsonl` stays.

Request body fields:

| Field | Type | Default | Required |
|---|---|---|---|
| `text` | string | — | yes (non-empty) |
| `exit_after` | bool | `false` | no — when `true` the runner shuts down after this turn |
| `wait` | bool | `false` | no — when `true` the response is held open until the agent replies (headless agents) |
| `exchange_id` | string | — | no — repeat it when retrying an accepted turn, so the turn runs once |

Response body fields with `"wait": true`:

| Field | Type | Notes |
|---|---|---|
| `text` | string | Concatenated `AssistantMessage.TextBlock` chunks for the turn |
| `exit_after` | bool | Echo of the request flag |

## Status codes

| Code | When |
|---|---|
| 202 | Turn accepted; poll the exchange, do not resend |
| 200 | `wait`: turn completed; `text` carries the assistant reply |
| 400 | Missing or empty `text`, or malformed JSON |
| 409 | `exchange_id` was already accepted with a different `text` |
| 502 | `wait`: runtime error from the SDK (`turn failed: <detail>`); details also in `session.jsonl` (`type: error, kind: sdk_runtime`) |
| 504 | `wait`: the wait elapsed (default 120 s, `SAC_A2A_TURN_TIMEOUT_S`); the turn may still be running |

## Remote agents — ssh-as-transport

For agents pinned to another host via `spec.host`, the runner stays on `127.0.0.1` (loopback only — no LAN exposure). Peers reach it through ssh:

```python
from scitex_agent_container.peer import post_turn
reply = post_turn("worker-a", "your message")
# resolves to ssh://laptop-a:18888/v1/turn → ssh + curl on remote
```

This works for ssh aliases that aren't DNS-resolvable from the caller (e.g., `laptop-a`, `worker-a`) and survives NAT.

## Concurrency / timeouts

- **Serial drain**: a new POST waits for the previous turn's `receive_response()` to finish before the SDK is queried again. Matches Claude Code's "next prompt waits" UX.
- **Wait cap** (`wait` only): 120 s (`SAC_A2A_TURN_TIMEOUT_S`); the SDK call itself isn't capped — the cap is local to the HTTP handler.

## Host-wide control plane — `sac listen`

`/v1/turn` is the **per-agent** wire (one HTTP server per long-lived runner, bound to `spec.a2a.port`). The **host-wide control plane** is a separate process: `sac listen` exposes `/v1/sac/{health,agents,agents/<name>/{status,send,card}}` for orchestrators to reach every agent on the host through one bearer-authenticated endpoint. `POST /agents/<name>/send` forwards turns into the live runner's `/v1/turn` when `spec.a2a.port` is set; otherwise it falls back to `claude --resume <sid> -p`. With `Accept: text/event-stream` it streams claude's stream-json output as SSE frames. See `10_cli.md` for the full route table.

Names in requests are taken as sent unless `listen.require_agent_tokens` is on in
`config.yaml`. With it on, a request that acts on an agent needs that agent's own token
(sac sends it from inside the container) or the operator token (the `sac` command on the
host sends it). A 403 says what to do; details in `docs/spec-reference.md`.

## Host commands — `POST /v1/host_exec`

Groups `developer`, `researcher` and `privileged` may run host commands (MCP
tool `host_exec_local`). `spec.host_programs` narrows one agent to named programs:

```yaml
spec:
  host_programs:                      # absent = no limit, [] = no host command
    - [bash, /home/me/bin/send.sh]    # argv must begin with exactly these
```

- With a list, `cwd` and `env` are refused; pass absolute paths in `argv`.
- A shell or interpreter needs an absolute script path next; `env`, `ssh`,
  `sudo`, `xargs`, `systemd-run` and the like are refused in the spec.
- 403 names the permitted programs. Do not look for a way around it: ask for
  the program to be added to the spec.
- It prevents mistakes and is no wall: an agent that can write its spec or a
  permitted script can change what runs. Starting other agents is not covered.
  Full list: `docs/spec-reference.md`.

## See also

- [10_cli.md](10_cli.md) — `sac listen` + `sac agents send` + `sac peer post-turn`
- [17_inbound-turn-endpoint.md](17_inbound-turn-endpoint.md) — full reference: detailed wire examples, comparison vs legacy A2A sidecar, implementation files, cross-host (`spec.host` / `sac --on`)
- [03_python-api.md](03_python-api.md) — `peer.post_turn()` + `peer.PeerError`
- [07_a2a-protocol.md](07_a2a-protocol.md) — JSON-RPC `message/send` surface (sidecar path for non-SDK runtimes)
