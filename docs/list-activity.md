# What every agent does now

```bash
sac agents list-activity                      # table
sac agents list-activity --html agents.html   # one page, also for a phone
sac agents list-activity --json --no-quota    # asks no account
```

It lists the agents that sac started and every Claude Code or Codex that runs in a tmux
session, on this host and on those of `sac host list`. It types nothing and changes no
agent. `?` means that a value could not be read.

| Column | Read from |
|---|---|
| Agent | the process below each tmux pane; a session without such a process is not listed. Agents of sac also from `sac agents list` |
| State | the screen of the pane. For an agent of sac without one, the events of its process |
| Idle (min) | the time since the last activity, for an agent that stands at its prompt |
| Model, effort | the last turn in its own conversation file |
| Account | the login in the environment of the process, or the login file of its home. For an agent of sac also what it was started with |
| Quota left | the vendor, asked now, once per account in use |
| Last activity | the last entry in the conversation, with those of its subagents (Claude Code) |
| Host | the host that looked |

States, in the order of the list: `question` (a menu waits for an answer), `idle`,
`unknown`, `working`, `stopped`. A few words beside it say why, for example
`usage limit`, `permission` or `login refused`.

- An account that is not stored in sac is called `own login`; a paid key is `API key` and
  has no quota.
- Asking a one-year Claude login is one tiny request to a model. On an account that is
  otherwise unused, that starts its 5-hour window. `--no-quota` sends none.
- An agent whose subagent still writes counts as active a moment ago: `idle`, 0 minutes.
- Agents that were defined and never started are not listed; `sac agents list -v` has
  them.
- A host that does not answer is named below the list, and the agents this host knows to
  be there are `unknown`. One with an older sac shows only
  its own agents, without what they do.
- `sac` must run on the host itself. In a container the tmux of the host is not visible,
  and the output says so.
- The page does not renew itself. Write it again with a timer; it loads itself anew every
  minute, and its time turns red after 15 minutes.

It cannot see agents outside tmux that sac did not start, those of other users, or those
on another tmux server (`--socket NAME`).
