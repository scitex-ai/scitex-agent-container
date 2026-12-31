# A program wakes an agent

A program leaves a text in a folder. A timer runs `sac agents send-from-folder`, which
types it into the tmux window of the agent, Claude Code or Codex. The agent needs no
port and does not have to be started by sac.

```yaml
# ~/.scitex/agent-container/config.yaml
wake:
  folders: [/home/me/wake]   # absolute; not writable for every user
  part_bytes: 1400           # most bytes typed in one go
  text_bytes: 20000          # a longer text is refused
  tries: 30                  # runs in which the window may refuse it
  settle_seconds: 2          # a younger file may still be written
  report_to: ""              # agent that is told when a text has failed
```

Only `folders` is needed; the other values are the defaults.

## Leave a text

```bash
echo "The nightly report is ready: /srv/report.html" > /home/me/wake/my-agent--report-17.new
mv /home/me/wake/my-agent--report-17.new /home/me/wake/my-agent--report-17.txt
```

- The name is `NAME--ID.txt`: the agent, then an ID of up to 80 letters, digits, `.`, `_`
  and `-`. Use every ID once.
- The agent reads `(wake report-17) The nightly report is ready: ...`. A longer text comes
  as `(wake report-17, part 1 of 3, read all parts first) ...`. The parts without these
  heads are together exactly the text.
- UTF-8 text without control characters. Links are refused.
- Who may write into the folder can tell your agents what to do. Keep it to yourself.

## What becomes of it

| Result | File | Meaning |
|---|---|---|
| `delivered` | `NAME--ID.txt.delivered` | The window took every part |
| `retry` | `NAME--ID.txt`, `.state` | Not now: no such window, a question is open, somebody scrolls, or text of a person stands in the input box |
| `failed` | `NAME--ID.txt.failed`, `.state` | It can never go, or the last try was used |
| `waiting` | `NAME--ID.txt` | An earlier text for the agent comes first, or it may still be written |

`.state` is JSON with `tries`, `parts_done` and `reason`. An agent gets one text per run,
the oldest first. Parts that it has are not typed again. The text itself is in no output,
log or `.state`. A working agent takes a text too; it reads it at its next step.

"Taken" means that the input box is empty again after Enter. It does not mean that the
agent has done anything about it.

If the reason is "it was typed but not taken", the part may still stand in the input box
and blocks every later text for that agent, until somebody sends or removes it. If the
program did take it, the next run types that part a second time.

## Every minute with systemd

`~/.config/systemd/user/wake.service`:

```ini
[Unit]
Description=Type the texts that programs left for agents

[Service]
Type=oneshot
# A user unit has a short PATH. tmux must be on it.
Environment=PATH=/usr/local/bin:/usr/bin:/bin
ExecStart=/home/me/venv/bin/sac agents send-from-folder --apply
# Do not stop it between typing and Enter.
TimeoutStartSec=30min
```

`~/.config/systemd/user/wake.timer`:

```ini
[Timer]
OnCalendar=*:0/1

[Install]
WantedBy=timers.target
```

Exit status: 0 nothing failed, 1 a text failed, 2 the configuration, a folder or tmux
cannot be used. Do not set `PrivateTmp`: the socket of tmux is in `/tmp`.

## Does it work?

`sac agents send-from-folder` alone only looks and changes nothing. `sac agents validate-wake`,
for a daily timer, goes the whole way with two stand-in windows on a tmux server of its own
and prints the first broken stage:

| Stage | Broken when |
|---|---|
| `config` | the section `wake:` is missing or unclear |
| `folders` | a folder is missing, or not only yours |
| `timer` | a text has waited 10 minutes and no run looked at it |
| `claude: tmux`, `codex: tmux` | no tmux server can be started |
| `...: window` | the input box is not recognized |
| `...: command` | `send-from-folder` itself does not run |
| `...: typing` | the window did not take the text |
| `...: whole text` | a part is missing or changed |
| `...: receipt` | the file was not renamed |

The stand-ins look like Claude Code 2.1.358 and Codex 0.180.0. When a later version draws
another input box, only a real window shows it: the texts then stay at `retry`.
