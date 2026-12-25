# Sessions that stand still at a menu

`sac agents check-screens` looks at tmux sessions of Claude Code and finds those that
wait at a menu nobody answers. It also sees sessions that sac did not start. It reads
the screens itself, so it works while every agent is at its limit.

```bash
sac agents check-screens 'work-*'                     # only looks
sac agents check-screens 'work-*' helper --account my-account \
    --apply --alarm-command /home/me/bin/send-alarm   # acts and tells
```

| On the screen | With `--apply` | Alarm |
|---|---|---|
| Usage-limit menu | Esc, once the account has quota again. Never another key: one choice costs money | after 10 minutes |
| "Do you want to proceed?" | "No" after 10 minutes with the same question. Never "Yes" | only when "No" did not help, see below |
| "Resume from summary" | the full session | after 10 minutes |
| Any other question | nothing | after 10 minutes |
| Limit message without a menu | nothing | like the usage-limit menu |

- A menu counts only at the end of the screen. The same words in a conversation do not.
- Directly before each key the screen is read again. No key is sent when the question
  has changed or somebody scrolls in the session.
- The ten minutes belong to the pane. The same question in another pane of the session
  starts its own ten minutes.
- A permission question is no alarm while sac can end it alone. The alarm comes when this
  or another permission question still stands 10 minutes after sac answered "No", or could
  not answer because somebody scrolls there. Three permission questions of one session
  within an hour are one alarm too, and its text says so: "asked for a permission 3 times
  within an hour". The output of each run names every open question as before.
- The screens are read without an AI model. Only the quota costs something: with
  `--apply`, while a session stands at its limit, each run sends one tiny request to a
  model with the account of that session, and with no other. Without `--apply` nothing
  is asked; the output says "quota not asked".
- `--account` names the account of the sessions that sac does not run, as listed by
  `sac accounts check-tokens`. An agent of sac is judged only by the account it was
  started with. If that has no stored one-year login, its quota is not known and its menu
  stays open.
- The alarm command gets plain text on standard input, one line per session. A session
  is named at most once an hour, and once more when it is over. If the command fails,
  the exit status is 1 and the next run sends the alarm again.
- `--alarm-language ja` writes the lines of the alarm in Japanese. Everything else that
  the command prints stays English.
- What was seen is kept in `check-screens.json`, see below. A damaged file means a new
  start.

## Sessions without a sign of life

`--silent-after 90` also names a session that left no trace for 90 minutes: "no sign of
life for 95 min". It never presses a key for that. The newest trace counts:

- The last entry of the session in its own Claude Code transcript, or in one of its
  subagents. The transcript is found through the process below the tmux pane
  (`~/.claude/sessions/<pid>.json`), for an agent of sac in the home of its container.
  If that fails, the output says "transcript unknown" and nothing is guessed.
- Status files that the session writes itself: `--report-age-file
  '/home/me/status/{name}.md'`. The option may be given several times.

A session may be silent for a good reason: it waits, or it has nothing to do. Leave it out
with `--except NAME`. Sessions whose name ends in `-plain` are always left out. Menus are
still reported for both. Without any known trace a session is not named; the output shows
its state.

## Agents that finished and wait for nobody

`--idle-after 10 --idle-message go-on.txt` types the text of the file into the session of
an agent that has stood at its empty prompt for ten minutes, and sends it. The time comes
only from the transcript, with those of its subagents. A status file does not count: a
timer may renew it while the agent does nothing.

- Nothing is typed while a question is open, while text that somebody typed stands in the
  input box, while somebody scrolls there, when the transcript is unknown, or when Claude
  Code is not the program in front of the terminal (stopped with Ctrl-Z, or ended).
- Enter is pressed only while the box holds the message and nothing else. If somebody
  types there or scrolls in that moment, the message may stay in the box, unsent. The
  alarm says that it was not taken.
- When the agent is idle again after three messages, the alarm says so once: it needs new
  work, not another message. Only messages that Claude Code took are counted.
- After that alarm the agent gets no message until it, or one of its subagents, has worked
  for 5 minutes in one go, or until 360 minutes have passed (`--idle-rest MINUTES`). A
  short answer to the message, or a timer that wakes the agent for a moment, is no work.
  Then it may get three messages again.
- Two sessions that show the same pane count as one agent.
- `--except NAME` and names that end in `-plain` are left out.
- An agent that a timer wakes every few minutes only to look at its mail does not count
  as idle.

## Is the watcher itself alive?

Every run with `--apply` writes its time and result into
`~/.scitex/agent-container/runtime/check-screens.json` (with `--socket NAME`:
`check-screens-NAME.json`), under the key `last_run`, also when a session or tmux could not
be read:

```json
{"last_run": {"at": 1800000060.0, "time": "2027-01-15T08:01:00+00:00", "exit_code": 0,
              "sessions": 12, "unreadable": [], "alarm_lines": 0}, "sessions": {}}
```

`exit_code` is `null` while the alarm is being sent, and `error` says why tmux could not be
read. If `at` is older than two intervals of the timer, the watcher does not run.

## Limits

Exit status: 0 looked at everything, 1 the alarm command failed, 2 tmux or a session
could not be read.

It cannot see:

- how long a session stood there before the first look;
- windows and panes of a session that are not the active ones;
- sessions on other hosts, of other users or on another tmux server (`--socket`);
- a program that hangs without a question, unless `--silent-after` is given;
- what a session does while one command runs for a long time: that looks silent.

## Every five minutes with systemd

`~/.config/systemd/user/check-screens.service`:

```ini
[Unit]
Description=Find agents that stand still at a menu

[Service]
Type=oneshot
# Absolute paths: a user unit has a short PATH. tmux must be on it.
Environment=PATH=/usr/local/bin:/usr/bin:/bin
ExecStart=/home/me/venv/bin/sac agents check-screens work-* helper \
    --account my-account --apply --alarm-command /home/me/bin/send-alarm
TimeoutStartSec=10min
```

`~/.config/systemd/user/check-screens.timer`:

```ini
[Unit]
Description=Find agents that stand still at a menu, every five minutes

[Timer]
OnCalendar=*:0/5
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now check-screens.timer
loginctl enable-linger   # so that it also runs while you are not logged in
journalctl --user -u check-screens.service -n 20
```

systemd does not expand `work-*`, so it needs no quotes there. Do not set `PrivateTmp`:
the socket of tmux is in `/tmp`. If you use `TMUX_TMPDIR`, set it in the unit as well.
