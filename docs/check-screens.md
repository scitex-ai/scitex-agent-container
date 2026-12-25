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
| Usage-limit menu | Esc, once the account has quota again. Never another key: one choice costs money | after 10 minutes; at once when every account is used up |
| "Do you want to proceed?" | "No" after 10 minutes with the same question. Never "Yes" | at once, and again when "No" was sent |
| "Resume from summary" | the full session | after 10 minutes |
| Any other question | nothing | after 10 minutes |
| Limit message without a menu | nothing | like the usage-limit menu |

- A menu counts only at the end of the screen. The same words in a conversation do not.
- Directly before each key the screen is read again. No key is sent when the question
  has changed or somebody scrolls in the session.
- `--account` names the account of the sessions that sac did not start, as listed by
  `sac accounts check-tokens`. For its own agents sac knows it. Reading the quota sends
  one minimal request per stored account, only while a session stands at its limit.
- The alarm command gets plain text on standard input, one line per session. A session
  is named at most once an hour, and once more when it is over. If the command fails,
  the exit status is 1 and the next run sends the alarm again.
- `--report-age-file '/home/me/status/{name}.md' --report-age-max 90` also names
  sessions whose own status file is older than 90 minutes. It never acts on them. A
  session without such a file is not named.
- What was seen is kept in `check-screens.json` in the runtime folder of sac. A
  damaged file means a new start.

Exit status: 0 looked at everything, 1 the alarm command failed, 2 tmux or a session
could not be read.

It cannot see:

- how long a session stood there before the first look;
- windows and panes of a session that are not the active ones;
- sessions on other hosts, of other users or on another tmux server (`--socket`);
- a program that hangs without a question. Only the status file shows that.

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
