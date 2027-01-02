# MCP cold-start connect race — root cause + fix

> **Scope: the Claude Code harness.** Everything below is a property of
> Claude Code's stdio-MCP *client*, not of sac or of MCP generally. An
> agent on another harness has a different MCP client and does not
> inherit these behaviours.

## The incident (2026-07-06)

Agents' `scitex-agent-container` (`sac mcp start`) and `scitex-todo`
(`scitex-todo mcp start`) **stdio** MCP servers intermittently fail to connect at
Claude Code session start — per-agent and racy (some agents connect, others do
not). The servers start healthy and write nothing to stdout; the failure is a
**client-side cold-start connect-timing race**:

- The heavy `fastmcp` import makes the stdio server slow to become ready
  (~4.4 s of `import fastmcp` on a cold / slow container FS — see profiling
  below), intermittently exceeding Claude Code's MCP startup/connect timeout.
- Claude Code does **NOT** auto-reconnect a failed **stdio** MCP (its
  3-initial / 5-mid-session retries are HTTP/SSE only). So a lost race leaves
  the agent missing `host_exec` / `agent_spawn` / `db_*` / the todo tools for
  the **entire session**.

### Profiling (coverage-free, `perf_counter`)

| phase | ms |
|---|---|
| `import fastmcp` | ~2100 |
| `from fastmcp import FastMCP` | ~2300 |
| import all 9 sac tool modules (eager) | ~40 |
| `FastMCP()` construct | ~6 |
| `register_all_tools` schema-gen (~35 tools) | ~300 |

`import fastmcp` dominates; the tool modules are ~40 ms.

## The fix

1. **`alwaysLoad: true`** on the critical stdio servers in `.mcp.json` — forces
   Claude Code to **block** on startup until the server connects (capped at
   `MCP_TIMEOUT`) instead of the default racy background connect. Real field
   (v2.1.121+; a harmless no-op on older clients). Stamped on defensively at
   materialize time by `runtimes/_mcp_reliability.inject_always_load`
   (`_to_home_deployers._deploy_mcp_merge`, `mcp_config._setup_mcp_from_servers`);
   the `.mcp.json` deep-merge preserves it.
2. **`MCP_TIMEOUT=30000`** (ms) in the agent launch env — the client MCP
   **startup** timeout (distinct from the per-server `timeout` field, which is a
   per-tool-call cap). Injected by `runtimes/_apptainer_listen_env.listen_env_flags`.
3. **Lazy-import** of the tool modules (`_mcp/server.py` imports them inside
   `_build_server()`, not at module load) so `import scitex_agent_container._mcp`
   stays cheap.
   Since 2026-12-31 the stdio server goes further: `_mcp/_stdio_front.py` answers
   `initialize` and the lists with kept answers of the real server, and `fastmcp`
   is loaded at the first tool call. The first start after a change of the code or
   of a library finds no kept answers: it is the real server at once, waits for that
   import as before, and keeps its answers for the next start.
   When the code on disk has changed by the time of that first call, the server is
   loaded as it is then; the client gets `notifications/tools/list_changed` if the
   tools differ, and an error as the reply if the server cannot be loaded. The
   code is compared by its contents (about 25 ms) before every answer. After a
   change it is compiled from source: Python would believe bytecode by size and
   time.
   Kept answers are not used when another user owns the file or its folder, when
   others may write them, or when either is a link; then the full server answers.
   Another process of the same user can still write an agent's own copy.
   `sac mcp channel --send-only` greets the same way (`_mcp/_channel_send_only.py`)
   and loads `mcp` at the first `a2a_*` call; its kept greeting fits any agent name. A
   channel that receives messages itself (without `--send-only`) does not.
   Kept answers are looked for in two places, and never in a folder that several
   agents can write: one agent could change the words that another agent's model reads.

   | place | who writes it | used when |
   |---|---|---|
   | `mcp-greeting/` in the installed package | only `sac mcp save-greeting`, at the install | it has the owner of the code, nobody else may write it, and the reading process can write neither the file nor the folder |
   | `~/.scitex/agent-container/runtime/mcp-greeting/` | the agent itself | as above: this user only |

   With nothing that fits, the full server answers and the agent keeps its own copy.

   **The install step.** The name of a kept file holds the path and contents of the
   code, the Python, the library versions, the `FASTMCP_*` settings and the client's offer.
   Made by the host's own Python it would not fit. So make it:

   1. in a throw-away container of the same image, with the package at the path where
      agents see it, and an empty writable folder of the host at `/out`;
   2. with the client of the agents, whose MCP configuration names, in place of the two
      programs, `sac mcp save-greeting --into /out --program start` and
      `sac mcp save-greeting --into /out --program channel`. Or send such a command the
      recorded first lines of that client (`server/discover`, `initialize`,
      `notifications/initialized`) on stdin. Each ends with an error if nothing was kept;
   3. copy `/out/mcp-greeting` into the package folder on the host, with the owner of the
      package. Containers mount it read-only.

   Repeat it after every change of the package, the image or the client. A forgotten
   step costs memory, nothing else. An agent that has the package writable ignores the
   folder, and could change the code there as well.
4. **Auto-heal boot self-check** — `sac mcp recover-connections` (`_mcp/_healthcheck.py`),
   run at boot via a `SessionStart` hook: logs the expected capability surface,
   detects failed critical MCPs via `claude mcp list`, and on failure alarms +
   requests a rate-limited `--fresh` self-restart. FAIL-OPEN — never blocks boot.
   This includes recovery; it is not a passive status read. The preferred server
   keys are `scitex-agent-container` and `scitex-cards`; the legacy `scitex-todo`
   Cards key remains accepted. `SAC_MCP_HEALTHCHECK_NO_RESTART=1` suppresses
   self-restart while retaining alarms.

## Knobs

| env var | effect |
|---|---|
| `MCP_TIMEOUT` | client MCP startup connect timeout (ms) — set to `30000` |
| `SAC_MCP_HEALTHCHECK_DISABLED` | `1`/`true` disables the boot self-check |
| `SAC_MCP_HEALTHCHECK_NO_RESTART` | `1`/`true` → alarm only, never self-restart |
| `SAC_MCP_HEALTHCHECK_STATE_DIR` | override the restart-cooldown sentinel dir |

## Not fixed here

Runtime dependency bounds are declared in `pyproject.toml`
(`fastmcp>=2.0,<4`), rather than an exact version pin. The read-only
`sac list-versions --json --live --base-only` command lists SciTeX package
versions across base images; it does not list dependencies such as `fastmcp`.
To inspect `fastmcp`, use the Python interpreter from the target runtime:

```bash
python -c "from importlib.metadata import version; print(version('fastmcp'))"
```

## See also

[`mcp-load-resilience.md`](./mcp-load-resilience.md) — the sibling **mid-session**
failure: a connected stdio MCP that gets **dropped under host load** (a handler
blocking on a jammed upstream → the client times out and drops the stdio server,
which it never reconnects). The fix there is prevention — bounded upstream
timeouts on every handler — plus the honest-UNKNOWN healthcheck referenced above.
