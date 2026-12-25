# What every agent does now

```bash
sac agents list-activity                      # table
sac agents list-activity --html agents.html   # one page, also for a phone
sac agents list-activity --html agents.html --lang ja --timezone Asia/Tokyo
sac agents list-activity --json --no-quota    # asks no account
```

It lists the agents that sac started and every Claude Code or Codex that runs in a tmux
session, on this host and on those of `sac host list`. It types nothing and changes no
agent. `?` means that a value could not be read.

| Column | Read from |
|---|---|
| Agent | the process below each tmux pane; a session without such a process is not listed. Agents of sac also from `sac agents list` |
| State | the screen of the pane. For an agent of sac without one, the events of its process |
| Idle (min) | the time since the last activity, for an agent that stands still |
| Model, effort | the last turn in its own conversation file |
| Account | the login in the environment of the process, or the login file of its home. For an agent of sac also what it was started with |
| Quota left | the vendor, asked now, once per account in use. On the page each account stands once at the top |
| Last activity | the last entry in the conversation, with those of its subagents (Claude Code) |
| Host | the host that looked |

The list begins with `question` (a menu waits for an answer), then `idle`, the longest
first, then `unknown`, then `working` and `just finished` by name. A few words beside a
state say why, for example `usage limit`, `permission` or `login refused`.

- `just finished` is idle for less than `--idle-after` minutes (10): a pause between two
  turns. An agent at its usage limit or with a refused login is `idle` at once. `--json`
  always says `idle`, with the minutes.
- Stopped agents, and those of which nothing at all could be read, are one line per host.
  The page has their names behind it.
- `--timezone` sets the zone of all times, else it is that of the machine; the page shows
  it. `--label NAME=TEXT` renames an account or a host, by its full name in `--json`.
  `--except-host` leaves a host out.

- An account that is called after a mail address is shown without the provider:
  `jane-example-com` is `jane`, unless two accounts would look the same. `--json` has the
  full name.
- An account that is not stored in sac is called `own login`; a paid key is `API key` and
  has no quota.
- Asking a one-year Claude login is one tiny request to a model. On an account that is
  otherwise unused, that starts its 5-hour window. `--no-quota` sends none, and
  leaves the quota out of the table and the page.
- An agent whose subagent still writes counts as active a moment ago: `just finished`.
- Agents that were defined and never started are not listed; `sac agents list -v` has
  them.
- Each host decides about its own agents. What is only on record here for a host that was
  not asked, or did not answer, is counted in one line below the list (`3 defined
  elsewhere, not asked`); `--json` has them under `elsewhere`.
- A host that does not answer is named below the list, on the page as `no answer`; the
  table and `--json` say why. One with an older sac shows only
  its own agents, without what they do.
- `sac` must run on the host itself. In a container the tmux of the host is not visible,
  and the output says so.
- The page does not renew itself. Write it again with a timer; it loads itself anew every
  minute, except while a folded line is open, and its time turns red after 15 minutes.

It cannot see agents outside tmux that sac did not start, those of other users, or those
on another tmux server (`--socket NAME`).
