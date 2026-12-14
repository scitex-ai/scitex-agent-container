---
description: |
  [TOPIC] Sealed agent -> plain-HTTP model endpoint (egress.forward)
  [DETAILS] A sealed run (spec.sandbox) reaches TLS hosts by egress.allow only.
  For a self-hosted OpenAI-compatible server on a host-loopback tunnel
  (http://127.0.0.1:PORT/v1), declare egress.forward; the proxy still decides
  and logs every connection.
tags: [scitex-agent-container-sealed-egress-forward]
---

# Sealed agent -> plain-HTTP endpoint (`egress.forward`)

Use when a sealed agent (`spec.sandbox`) must talk to a model server that is
plain HTTP on the HOST's loopback — e.g. vLLM in a time-limited HPC job,
tunnelled to `http://127.0.0.1:18780/v1`. `egress.allow` cannot do this (it is
CONNECT/TLS only, and IP literals are refused there).

```yaml
spec:
  available_engines:
    my-vllm:
      model: my-model
      provider:
        base_url: http://127.0.0.1:3129/v1      # the IN-CONTAINER forward port
        auth_token_env: MODEL_ENDPOINT_API_KEY
  sandbox:
    egress:
      allow: [pypi.org:443]                     # may be [] when the forward is the endpoint
      forward:
        - {listen: 127.0.0.1:3129, to: 127.0.0.1:18780}   # to = the host tunnel
    env:
      model_key: MODEL_ENDPOINT_API_KEY         # the key travels ONLY this way
```

Plain command: `sac sandbox exec ... --egress-forward 127.0.0.1:3129=127.0.0.1:18780 -- CMD`.

Rules (each is refused with a message otherwise):

- `to` is an IP literal + port — never a name (no DNS, no rebinding).
- `listen` is `127.0.0.1:PORT`, not 3128, one port per entry.
- Only that exact `to` is admitted; any other loopback port, spelling
  (`localhost`, `127.1`) or absolute-form `GET http://...` is 403 and logged.
- Never put a key in the URL or forward entry: `env.model_key` is the one secret path.

Verify a run: `<run_dir>/out/egress_allowed.jsonl` has `"forward": true` lines
for the target; `outcome.json` `policy.egress_forward` lists `LPORT=IP:PORT`.
Full guarantees: `docs/sandbox.md` "Plain-HTTP endpoints".

Which model served the run: at start SAC asks `GET <base>/models` once from the
HOST (forward listen mapped to its `to`; key in the header, 10 s, no retry) and
writes `outcome.json` `served_model` = `{probed_at, base_url, models: [{id, root,
max_model_len, owned_by, created}], identity, errors}`. Add
`provider.identity_file: ~/path/endpoint.json` (the serve job's own JSON) to
copy its content + sha256 into `served_model.identity`; secret-named keys are
stripped. A failed probe or missing file is an `errors` entry, never a refusal.
