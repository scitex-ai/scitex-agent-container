---
description: |
  [TOPIC] Model endpoint unreachable -> release the slot
  [DETAILS] `sac agents status <name> --json` and a sealed run's outcome.json
  carry `model_reachability` (ok | unreachable | unknown), read from the
  harness's own log, so a runner can stop a run whose model endpoint is gone
  instead of waiting out its budget.
tags: [scitex-agent-container-model-reachability]
---

# Model endpoint unreachable (`model_reachability`)

When the model endpoint disappears (tunnel down, serve job ended), Hermes
retries, logs `API call failed after N retries. Connection error.`, ends its
turn and idles. Nothing exits, so a runner waiting for a done-marker holds the
slot until its budget. Read the verdict instead:

```bash
sac agents status <name> --json | jq .model_reachability
sac agents status <name> --json --reachability-grace 60   # shorter grace
```

```json
{"state": "unreachable", "reason": "...", "harness": "hermes",
 "source": "hermes logs/agent.log", "successful_calls": 7, "failures": 1,
 "connection_failures": 1, "first_event_at": "2026-12-14T17:09:58.120",
 "last_event_at": "2026-12-14T17:11:11.981", "last_success_at": "...",
 "last_error_at": "2026-12-14T17:11:11.981", "error_type": "APIConnectionError",
 "seconds_since_last_error": 131.4, "grace_seconds": 120.0}
```

- `unreachable`: the LATEST main-loop model event (`agent.conversation_loop`)
  is a failed-after-retries with a connection-type error (connection error,
  timeout, refused) and no call has succeeded for `grace_seconds` (default 120).
- `ok`: the latest call succeeded, or it failed with an error the endpoint
  itself returned (401, 429, 5xx: `error_type` names it). Recovery after an
  outage reads `ok` again.
- `unknown` + `reason`: another harness (only Hermes is read today), no log, no
  model call yet, or a connection failure still inside the grace.

Timestamps are the log's own local wall-clock strings. Only counts, times and
the exception class name are reported, never log text, prompts, URLs or keys.

A sealed run (`spec.sandbox`) also writes the block into
`<run_dir>/out/outcome.json` at finalize, with `grace_seconds: 0` (the run is
over, nothing can recover), next to `harness` recorded at start.

Runner pattern: poll status; on `state == "unreachable"` call
`sac agents stop <name>` and record the run as infrastructure failure, not as
an agent result.
