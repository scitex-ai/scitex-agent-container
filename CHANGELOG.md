# Changelog

All notable changes to `scitex-agent-container` (sac) are recorded here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [SemVer](https://semver.org/).

## [Unreleased]

## [0.49.0] - 2027-01-02

### Added

- `sac agents send-from-folder [FOLDER...]`: a program can wake an agent. It leaves a file
  `NAME--ID.txt` in a folder named under `wake.folders` in `config.yaml`. This command, run
  by a timer, types the text into the agent's window, Claude Code or Codex. Long texts come
  in numbered parts. Each file ends as `.delivered` or `.failed`, with the reason beside it.
  Without `--apply` it only looks. The texts appear in no output and no log.
- `sac agents validate-wake` tests this with two stand-in windows and names the step that is
  broken. See `docs/wake-from-folder.md`.
- `spec.apptainer.launch_guard` names a program that checks the host and then starts the
  agent. When it refuses, the agent does not start. For agents in a terminal only.
- `run.in_memory: true` under `spec.sandbox` keeps the folder of a sealed run, and each file into
  which sac writes its sign-in, in memory and not on a disk. The token file that the definition
  names stays where it is. It needs Linux 6.4 or newer and a memory folder mounted with `noswap`,
  and works with Claude Code only. See `docs/sandbox.md`.
- The status line shows the effort level of a Claude Code session after the model
  (`effort: high`), when Claude Code names one.
- `sac agents list-activity --resting AGENT` shows an agent that is idle on purpose as
  resting, below the others. A question that it asks is still shown as a question.

### Changed

- The two helper programs that stand idle beside an agent need far less memory. Until its
  first tool call, `sac mcp start` holds about 20 MB instead of 70. The first start after an
  update is a full start, because it prepares the short greeting for the later ones. An
  install can prepare it too: `docs/mcp-cold-start.md`.
- `sac mcp channel --send-only` also loads its library only when it is first used. A channel
  that receives messages works as before.
- Making an agent card alone no longer loads the whole A2A library (about 30 MB less).
- `sac agents start --dry-run` and `sac agents explain` never build or download an image; one
  that is not there is named. For a run in memory they also prepare no home and write no file of
  the agent. What they can still make, when it is not there yet, is what other `sac` commands
  make too: sac's log file of the day, to which they add no line, and the list of known hosts
  (`~/.scitex/dev/hosts.yaml`). No sign-in and no token is in either.
- The code check `STX-SAC001` reports a record with a name and an address only when it also
  has a field that belongs to an agent card.

### Fixed

- A Codex agent that moves to another account starts. Its resumed conversation shows the old
  account's usage limit once more, and sac took that for a limit that holds now.
- **Taking over a conversation from Claude Code to Codex.** When a conversation had thinking in
  it, the service sometimes refused to continue it (`unsupported_persisted_item_context`).
  Thinking is now carried over as text that is marked as a thought; empty thinking is left
  out. We continued such a conversation live on 2 January 2027, with an invented one. That the
  old form of the thinking was the cause is likely, not proven: in that trial the old form
  could be continued too.
- In both directions, a conversation is not taken over when its converted form holds a kind of
  record that is not known to be safe to send again. The agent is then not stopped and keeps its
  engine.
- When the service refuses to continue a conversation, the error of an agent without a
  terminal says so and names the way out: `sac agents restart NAME --fresh`, then the handoff.
- A rare line-break character inside a text no longer breaks the takeover of a conversation.
- An agent that changed to another topic branch in its own working folder can be started
  again. A different folder put in its place is refused.
- The check of an agent's working folder before a start runs no program that the folder's git
  settings name. A changed file that only such a program could judge (for example with
  git-lfs) stops the start, with the file named, instead of passing unseen.
- The cache of parsed definitions is now readable only by its owner. A cache that others could
  read, left by an older version, is thrown away and made again.
- `sac sandbox exec`: `-e`, `--env` and `--env-file` in the command behind the image reach that
  command. Before, they were removed, so `-- test -e FILE` always answered 1.
- Claude Code's window that suggests a language-server plugin no longer opens in front of
  an agent's input line.
- `sac listen` no longer keeps a processor core busy with the heartbeats of many Codex agents. With
  81 of them one round takes about 1 second instead of 140.
- A Codex agent gets its heartbeat again when its session file is larger than 64 MiB, or when its
  conversation was taken over from Claude Code.
- One agent with an unreadable folder or a damaged file no longer costs the other agents their
  heartbeat. An unreadable folder is named once in the log.
- A memory limit (`spec.apptainer.memory_max`) or a `launch_guard` with a value that would have been
  ignored, such as `false` or `0`, is refused with the name of the field. So is one of the two
  on an agent without a terminal and in `sac sandbox exec-agent`, which do not apply them.
- `sac agents list --no-fanout` and `sac agents list-activity` no longer sign in to other hosts
  when they list this one. (`list-activity` still asks the other hosts for their own agents.) An
  agent that was started elsewhere is listed with its host and the status `unknown`.

### Documentation and tests

- Releases are made by the standard release program of all SciTeX packages, on GitHub's machines:
  it publishes a commit of `main` whose pull request passed the checks, and searches the files
  for keys and for paths of our machines first. Afterwards `check-pypi-after-release.yml` looks
  whether PyPI really serves the version.
- Account names in examples, comments and tests are invented ones.
- The tests start their tmux windows on a tmux server of their own, not on that of the person who
  runs them. They get an empty home folder and none of the keys in that person's environment, and
  a test that calls `ssh` or a cluster command by name, without a stand-in of its own, fails.
  This guards against mistakes; it is no closed box (`tests/conftest.py` says what it does not
  cover).
- README: commands brought up to date; `sac mcp start` is named as sac's own MCP server.

## [0.48.0] - 2026-12-25

**Before the first host gets 0.48.0**, add the new column `host_programs` to the shared database:
see "0.48.0" in `docs/deploy-runbook.md`. Older versions go on working with it.

### Added
- `listen.require_agent_tokens: true` in `config.yaml`: starting, restarting, deleting,
  reading the transcript of, and sending to an agent, replacing its definition, and
  `host_exec` need the agent's own token or the operator token. The default is `false`:
  names are taken as sent unless `listen.require_agent_tokens` is on. Agents started by
  an older version send no token, so restart them before you turn it on. `sac listen`
  says at its start which rule holds. The operator token is a file that `sac listen`
  writes and the `sac` command on the host reads; see `docs/spec-reference.md` for this
  and for what is not covered.
- `sac accounts check-tokens --left-over-above PERCENT --within DURATION` finds the
  accounts that still have more than that much of their weekly quota left shortly before
  its reset, when it would be lost. Each account is `left-over`, `fine` or `unknown`, also
  in `--json`. `--alarm-command` gets one line per account, once for each reset.
- `sac agents list-activity` lists every agent and what it does now, also the Claude Code
  and Codex sessions in tmux that sac did not start, on this host and its peers: state
  (question, idle for how many minutes, unknown, working, stopped), model and effort,
  what is left of the account's quota, last activity, host. `--json`, and `--html FILE`
  for one self-contained page. What cannot be read is shown as `?`. It types nothing and
  changes no agent. See `docs/list-activity.md`.
- The page of `sac agents list-activity --html` is made for a person with a phone. Each
  account stands once at the top with what is left; then questions, agents that stand
  still, and the others by name. Idle for less than `--idle-after` minutes (10) is `just
  finished`. Stopped and unreadable agents fold into one line per host. New:
  `--lang ja`, `--timezone`, `--label NAME=TEXT` and `--except-host`.
- `sac agents check-screens --idle-after MINUTES --idle-message FILE` tells an agent to
  go on that has finished: it stands at its empty prompt, and neither it nor one of its
  subagents wrote anything for so long. Text that somebody typed there is never touched.
  An agent that is idle again after three such messages is reported once: it needs new
  work. It gets no more until it has worked for 5 minutes in one go, or `--idle-rest`
  minutes (360) have passed. Nothing is typed where Claude Code is not the running program
  or somebody scrolls. Sessions that end in `-plain` and those of `--except` are left out.
- `sac agents check-screens --alarm-language ja` writes the alarm in Japanese.
- The Workspace image has a life cycle. `sac image build workspace` looks for secrets and
  own names itself, needs the list of own names, and publishes nothing when a check
  fails. A new version is `built`; `sac image set-verdict VERSION --passed` makes it
  current, `--failed REASON` does not. For the current version `--failed REASON`
  brings the last good one back. `sac image list-versions [--json]` prints
  `versions.json`, which SciTeX Hub reads (form in `docs/images.md`).
  `sac image remove-ended-versions --in-use-command CMD [--apply]` removes versions that
  are past their last day and that no project uses. The weekly job
  `workspace-image-build` (Sunday 22:00 Asia/Tokyo) is off until a host names it;
  `--alarm` sends one message when a build fails.
- `sac agents resume-rate-limited --switch-account --engine-when-used-up` lets an agent go
  on with Codex, with its conversation, when no Claude account can run. Only agents whose
  spec names `engine_when_used_up` change, also those with one single login, if it is a
  one-year token. The agent comes back while it is idle, after
  at least 5 hours, when a Claude account has 30% or more left, or at once when all GPT
  accounts are used up and a Claude account can run. With `CODEX_HOME` exported sac cannot
  take the conversation along, so the engine stays as it is and the report says why. Off
  by default.
- `spec.engine_when_used_up: KEY` names the Codex engine an agent may go on with when no
  account of its own engine can run. The conversation then goes to OpenAI. Empty or absent
  means never. An agent that is on it stays on it at every start and restart until
  `--engine` names another. `sac agents check` prints the engine.
- `sac agents check-screens NAME_PATTERN...` finds tmux sessions of Claude Code that
  stand still at a menu, also sessions that sac did not start. It only looks unless
  `--apply` is given. With it, the usage-limit menu is closed with Esc once the account
  has quota again, a permission question is answered "No" after 10 minutes (never "Yes")
  and reported only when that did not help or when it is the third within an hour, and the question after a restart gets the full session.
  `--alarm-command` gets one text for all sessions, each named at most once an hour and
  once when it works again. `--silent-after MINUTES` also names sessions without a
  sign of life in their own transcript or status files. Each run is noted under
  `last_run` in `check-screens.json`. It reads the screens without an AI model. Only
  with `--apply`, and only while a session stands at its limit, it asks the account of
  that session for its quota: one tiny request to a model.
- `sac agents resume-rate-limited --switch-account --move-before-limit` moves an idle
  Claude Code agent to another account before its own is used up: when less than 10%
  of its quota is left and the account a start would take has at least 20 percentage
  points more. It moves only while no turn, no unsent text and no background work is on
  the screen, looks once more directly before the stop, moves an agent early at most
  once in three hours, and sends at most one agent per pass to the same account. Off by
  default. Without `--apply` it changes no agent and names for each one why it would or
  would not move.
- The agent image has `zstd` and `unar`. `unar` opens ZIP files with Japanese file names
  written on Windows, which `unzip` turns into unreadable names.
- `sac image build workspace` builds `scitex-workspace`, the image that customers of
  SciTeX Hub get in the Workspace console: JupyterLab, the SciTeX packages, TeX with
  Japanese fonts, and no agent program. The build stops when a package is older than
  promised (scitex-stats 1.4.2: older ones compute wrong p-values), when a package
  of an agent is in it, or when scitex-writer cannot make a PDF of a new paper. A package list and a sha256 are written beside the image.
- `sac image verify-no-secrets IMAGE [--json]` reads every file of an image and reports
  keys, tokens, git histories, private packages and own addresses by path, never by
  value. Exit status 0 clean, 1 found, 3 could not check. `--internal`, for an image
  that stays with you, leaves out own addresses inside installed packages.
- Skill page `36_agent-names.md`: an agent that works on a schedule has its rhythm as the
  first word of its name (`daily-scitex-tester`).
- The agent image can compile Japanese and Chinese papers: `texlive-lang-cjk`,
  `texlive-lang-chinese`, `fonts-noto-cjk` and `poppler-utils` are part of it, and
  scitex-writer is at least 2.59.0. The build turns one English and one Japanese paper
  into a PDF, reads the text back, and stops when that fails.
  xeCJK uses the Noto Japanese fonts when a paper names none: its Chinese default
  dropped characters such as U+8133 from the PDF without an error.
- The image build tries a failed download again, up to five times. Before, one dropped
  connection threw away the whole build.
- `spec.host_programs` limits an agent to named host programs, for example
  `[bash, /home/me/bin/send.sh]`. Until now an agent of the group developer,
  researcher or privileged could start any host command through
  `host_exec_local`. Without the field nothing changes; `[]` permits none. With a
  list, a request may not set `cwd` or `env`. A refusal names the permitted
  programs; a policy that cannot be read refuses. Starting other agents is not
  covered, and an agent that can write its own spec or scripts can get around it:
  `docs/spec-reference.md` says what is not protected.
- `sac accounts render-usage-page --out FILE [--lang en|ja] [--ledger CSV]` writes one
  HTML page on all AI accounts: what is left of the week, and on one time axis the
  resets, the days without quota and the end of a cancelled plan; `--mark TIME=TEXT`
  adds a line for a date of your own. Below: extra credit, gift credit, paid API keys,
  models used in 7 days, models you can use, and payments from a CSV file. `--json` prints the same data. A
  vendor that does not answer is shown with its last value and the time of that value;
  what is not known is shown as unknown. Nothing is written if the page would hold an
  e-mail address or a login. Logins are read, never renewed.
- The stored Claude usage also has `used_pct_7d_precise`, `extra_usage`,
  `promo_credits` and `model_limits` (weekly limits of one model); the Codex rows of
  `sac accounts list --json` also have `plan`, `has_credits` and `has_promo`.
- `sac image list-outdated [IMAGE ...] [--json]` shows which images hold old
  SciTeX packages and which agents use them. It reads the versions inside each
  image and compares them with PyPI. A running agent that was started with
  another image than its definition names now is shown with both and counts as
  old. The exit status is 0 when all is current, 1 when something is old and 3
  when something could not be read, so "could not check" never looks like
  "current". Agents of other hosts are counted, not checked.
- Hermes agents get the skills and MCP servers of the shared agent folder
  (`~/.scitex/agent-container/.agents`, and the same folder in the project). The
  agent's own `.mcp.json` wins, `null` removes a server or a key, and
  `exclude_skills` works for shared skills too. Private skills (`private` or
  `…-private`) are never handed over. A sealed agent (`spec.sandbox`)
  gets nothing from it. A broken file there stops the start; the error names the
  file and never shows a value.
- `sac sandbox exec-agent NAME --input DIR --prompt-file FILE --expect FILE --out DIR
  --timeout SECONDS [--json]` gives one task to a sealed Claude Code or Codex agent and waits
  for the result. The input is read-only; the new folder `--out` holds what the
  agent wrote, the evidence (conversation, network log, sha256 of the input) and
  `result.json` with status, reason, working time and token counts. The exit status
  tells a missing file, a failed agent, a refused start and a time-out apart.
- `spec.apptainer.memory_max` (for example `"16G"`) limits the memory of an agent
  and everything it starts. Beyond it only the largest process of that agent
  ends; before, forgotten processes of one agent could take down the host.
- `spec.sandbox.tools`: a sealed Claude Code agent must name the built-in tools it
  may use; the start is refused without the list. Before, it was offered tools
  that publish pages or message other sessions through the model's own host, past
  the network seal. Connectors of the account are off as well.
- A Codex TUI agent can run sealed (`spec.sandbox`). Before, it never started,
  because the seal hides sac and Codex was started through sac. It gets no tool
  that works through the model's own host: live web search, image generation, apps
  and plugins are switched off. Hermes and OpenCode have not been examined for
  such tools yet.
- An agent keeps its conversation when it changes between Claude Code and Codex:
  `sac agents restart NAME --engine KEY` converts the newest conversation and goes
  on with it, and the same on the way back. The older session is never changed.
  If it cannot be converted, a restart is refused while the agent still runs;
  `--fresh` begins empty. `sac agents install-converter` installs the converter.
- `sac agents convert-history` writes a Claude Code session as a Codex session,
  or the reverse, so an agent can change its harness and keep its conversation.
  It keeps the session id, shortens the copy to what fits a context window and
  never changes the source. `--workdir` names the new agent's folder when it is
  not the old one. It needs `txcript` 0.14.4, checked by checksum.
- `spec.claude.token_file` names a file with a long-lived token from
  `claude setup-token`. The token is never renewed, so several agents can share
  it. The file must be readable by its owner only.
- `sac accounts add-token NAME...` logs in to several Claude accounts for one
  year each, and `sac accounts check-tokens` shows their quota. With
  `token_file: ~/.scitex/agent-container/claude-login/*/token` every start takes
  the account with the most quota left per hour until its weekly reset, because
  unused quota is lost then.
- `sac accounts add-codex NAME...` logs in to several Codex accounts. With
  `subscription.account: "openai:*"` every start chooses in the same
  way.
- `sac agents resume-rate-limited --switch-account` restarts an agent that is at
  its usage limit on another account with quota left, with the same conversation.
  It is off by default and needs a spec that names several accounts.
  `--several-accounts-only` leaves all other agents alone, and the new job
  `scitex-agent-container-move-limited-agents` runs both every five minutes. An
  agent at its limit whose spec names one account is reported as `ONE-ACCOUNT`,
  one for which no account is free as `NO-FREE-ACCOUNT`. `--alarm-command` runs
  a command of yours once for every agent that comes to such a standstill.
- An agent whose Claude account changed carries its conversation over by itself.
  sac answers Claude's question with "Copy to ... and continue", each key only
  after it has seen which row is selected. The copy has a new session id, and
  later starts follow it although `resume_id` names the old one. **The new account
  then sees the history**: give an agent only logins that may see it.
- Plain matplotlib draws Japanese labels in the `sac-scitex` image by default.
- `sac image build` no longer copies hook logs from the source checkout into the
  image. They hold blocked commands and local user names.
- The `sac-scitex` image requires figrecipe 0.54.1 or later (readable month
  labels on the x axis).
- Container images ship a Japanese font (`fonts-noto-cjk`), precompiled Python
  files in `/opt/venv-sac`, and every exact package version in
  `/opt/python-packages.txt`.

### Changed
- Starting an agent with a full home folder is much faster: the search for its prompt
  files looks at names first. In one home with large package caches: 32 s before, 2 s
  now, and a start searches several times.
- **Upgrade step**: `node_comms_policy` has the new column `host_programs`. In a
  database where sac may not change tables, add it before the first host gets this
  release; otherwise no agent starts and no message is delivered there. The command
  is in `docs/deploy-runbook.md`. sac 0.47.2 keeps working with the new column.
- The pages about bring-your-own machines and WSL connectivity use example names and
  addresses.
- The tests, the import check, the quality audit and the docs build of a pull request run
  on GitHub's machines when the organization variable `CI_CHECKS_RUNS_ON` says so.
  Releases stay on our own.
- The two hooks that sac runs on every tool call cost much less CPU time, with the
  same decisions and the same stored events. `event ingest` writes the event without
  loading the command line tool, and `deny_self_matching_pgrep_wait.sh` starts Python
  only for a command that holds `pgrep` and `while` or `until`. The settings of an
  agent stay as they are. Copy the new hook files to where your agents get them from.
- The agent image contains scitex-cards 0.56.26 (it was 0.53.4).
- Pin the shared `scitex-ai/.github` workflows to `68e52b9`. The throwaway
  PostgreSQL of the test jobs keeps its data in memory, so its start does
  not wait for a busy runner disk.
- Direct callers of a headless agent's `/v1/turn` that read the reply from the
  response must send `"wait": true`. Agents pick this up with a new image.
- The guide says how a Claude agent in a container and Claude Code sessions on
  the host can write to each other (`docs/talking-to-agents.md`).

### Fixed
- Inside a container, starting, restarting and deleting an agent, and the other requests of
  the `sac` command to `sac listen`, send the agent's own token, as `host_exec` does. An
  agent started by an older version has no token; its requests go out as before.
- The session-start hook that removes old worktrees keeps a worktree that holds ignored
  files other than caches, such as notes under `GITIGNORED/` or a `.env`, and one that a
  process works in.
- `host_exec` takes only finite, positive time limits.
- The clean-up of worktrees keeps a worktree with untracked files also when git is
  configured to hide them (`status.showUntrackedFiles=no`).
- A `host_exec` command that restarts the listener is in the log before it starts, and runs
  in the folder the request names.
- `sac listen` goes on answering other requests, `/v1/health` too, while it checks that an
  agent it has just started is up.
- `host_exec` refuses an agent token that is not recognised. A call that only names its
  agent, without a token, still works by default and is in the log as `identity: claimed`.
- `DELETE /agents/NAME` on `sac listen` goes by the agent token of the request and by the same
  rule as a restart: the agent itself, agents above it in the lineage, the groups that may
  manage it, and the operator on the host. It says "stopped" only when the process has
  ended; after 15 seconds it answers with status 504 and `"stopped": false`.
  Reading a transcript (`/agents/NAME/tail`) also goes by the agent token of the request.
- `sac listen` answers a host-wide key with a non-ASCII character with status 403 instead
  of 500. A transcript or a waiting agent token that is a link is not read.
- `sac listen` accepts only plain agent names: letters, digits, `.`, `_` and `-`, a letter
  or digit first, no `..`. Other names get status 400. An agent may replace an existing
  definition only if it created that agent; the operator on the host may as before.
- When a request to `sac listen` carries an agent's own token, starting and restarting
  agents go by the rights of that agent. A `caller` field that names another agent, or a
  token that is not recognised, is refused with a message. A request with the host-wide
  key alone works as before.
- Stopping a session right after its start no longer fails now and then. The processes of a
  terminal were listed before tmux had set it up, or its systemd scope was already removed
  when sac looked whether it was empty. sac now lists them again for up to 2 seconds, and
  counts a removed scope as empty. It signals only a terminal that leads its own session.
  A process that tmux moved to another scope no longer counts as ended. When a stop fails,
  the log names the reason.
- sac inside a container no longer says that it stopped a headless agent of the host. It
  cannot see the processes of the host, so the agent counts as running there, the stop
  fails, and no second one is started.
- A move to another host (`sac agents relocate`) that ended after the handover can be
  finished: run the same command again. It refused forever before, and also blocked a move
  to any other host.
- A message is typed into an agent's terminal once, also when it has to be tried again. If
  the Enter key was lost, the next try only presses Enter. If the agent took the message
  but the database was away, the next try writes the result and types nothing.
- `sac dev migrate-job-names --yes` no longer installs the renamed unit when the old one could
  not be stopped. A failed stop counts as harmless only when systemd says that the unit
  does not run; otherwise the job stays as it was and the command fails.
- `sac agents stop` says that an agent stopped only when it no longer runs. If its process
  outlives the stop, the command fails, and the agent stays in the registry, so `start`
  does not begin a second one. `--force` with an unreadable spec and `agents delete` check
  the same.
- A forced start (`sac agents start NAME --force`, also used when an agent restarts itself)
  never runs a second container beside the first. A headless agent that ignored the stop
  kept running, and both used the same conversation. Now the start waits, then ends the
  old process, and starts nothing if that fails.
- A pid file counts only for the process it was written for. After a reboot the number can
  belong to another program: a headless agent then looked alive and did not start, and
  stopping an agent, its turn bridge or its A2A server could end that other program.
- The check whether an agent runs on another host, and the start there, refuse a host whose
  SSH key is not in `known_hosts`. For a host outside the table of peers, or when that table
  could not be read, any key was accepted. An unreadable table is now named in the log.
- A message queued for a working agent (`sac agents send --queue`) is sent only while the
  input box holds that message and nothing else. Before, Enter could also send a line that
  a person had begun there. Nothing is typed while somebody scrolls in the pane: Enter
  went to the copy mode of tmux and the message stayed in the box.
- A field of another version of sac in `check-screens.json` no longer discards all that
  `sac agents check-screens` remembers.
- `AgentConfig(...)`, `ClaudeSpec(...)` and `ApptainerSpec(...)` with values by position
  give the same result as in 0.47.2. The new fields had shifted the ones after them.
- `sac agents relocate` refuses before it stops the agent when the agent's worktree on
  the target is on a branch the start there would refuse, such as `develop`.
- A restart no longer kills a container that is unmounting when its agent ended only
  during the 15 seconds the restart waits. It gets the same 3 minutes as an agent
  that ended earlier.
- `sac agents restart NAME --engine KEY` converts the conversation on trial before it
  stops the agent. An empty or unreadable conversation, a failing converter or a
  folder without write permission, also the one inside the store that the session goes
  into, now refuses while the agent still runs.
- `sac agents start NAME --fresh`, and `session: fresh` in the definition, begin a new
  conversation for a headless agent too. Before, a stopped agent went on with its
  saved conversation. The old conversation stays on disk. For an agent whose definition
  lies in a project, the start forgets the session noted in that project, not that of an
  agent of the same name in the home folder.
- `sac image verify-no-secrets` reports a password in the environment script of a sandbox
  folder. It read the folder `.singularity.d` under a wrong name and said "nothing found".
  Image files (`.sif`) were read correctly.
- `sac image verify-no-secrets` also reports a password that comes from the Docker image
  an image is built on, in folders and in image files. apptainer writes such a variable
  in a form that was skipped.
- The build of the agent image and the Workspace image stops when the English test paper
  cannot be made. Before, only the text of the Japanese one decided.
- `sac agents send --queue` works with headless agents. They refused the message with
  "invalid turn request"; it now waits behind the current turn like every other one.
- The reply of a headless agent behind an `AgentProxy` can be collected: the proxy
  forwards `GET /v1/exchanges/<id>` too. It passed on the receipt of a turn, but the
  address in it did not exist there, so a sender that waits got an error.
- `sac agents relocate` accepts an agent with `account: NAME` when the target has the
  renewable browser login of that account but no one-year token, as a start does. Only
  the login of that account counts, not `~/.claude` of the target.
- A sealed Codex agent finds its login whatever `env.model_key` names. The seal had
  dropped `CODEX_HOME`, so Codex looked in an empty folder unless the spec allowed that
  name itself.
- A Claude agent with `account: NAME` starts and restarts when that account has only the
  one-year token of `sac accounts add-token`. The start looked for a browser login, so it
  was refused, or moved the agent to another account. Such an agent now stays on the
  account it names, as with `token_file`. A paused account is still not used.
- `sac agents start --dry-run`, `sac agents explain` and a restart that is refused no
  longer change the login of a Codex agent that is running. When the spec had come to
  name another account, they had pointed the running agent to it, where its container
  could not read it. The login now changes only when the agent really starts.
- A Codex agent started with `CODEX_HOME` set to the folder of a stored account no longer
  destroys that login. sac had replaced the file by a link to itself.
- sac recognizes the input prompt of Codex 0.180.0. That version writes the model as
  "GPT-6.3 Astra"; sac expected one word and took the idle agent for blocked.
- `sac agents resume-rate-limited --switch-account` no longer restarts an agent at its
  limit on the same account while telling it that it has another. That happened when
  all other accounts were used up and the quota of its own could not be read. The agent
  is reported as NO-FREE-ACCOUNT instead.
- `sac agents resume-rate-limited --switch-account` looks at the engine an agent runs
  on, not only at its spec. An agent that was started on Codex with `--engine` and
  reached the limit of its GPT account was judged by the old limit of its time on
  Claude: it was only told to go on. Now it moves to another GPT account, or to the
  engine of its spec when none is free. A Claude limit that Codex shows from the taken
  over conversation counts no more.
- `sac agents resume-rate-limited --engine-when-used-up` does not restart a Codex agent at
  its limit on the same used-up GPT account when the quota of that account cannot be read.
  The agent is reported as NO-FREE-ACCOUNT.
- An agent whose spec names its worktree starts again after it changed to another topic
  branch there. The start was refused with "worktree ownership conflict". Another agent's
  worktree and protected branches are refused as before.
- A start task that fails no longer leaves Python's message "Future exception was never
  retrieved" behind. It came at some later moment, once in the middle of JSON output.
- The dialogs of Claude Code are recognised whatever their capitals. Newer versions write
  "enter to confirm", so a start with a long conversation waited at "Resume from summary /
  Resume full session" until somebody answered.
- `sac agents restart`, and the move to another account at a usage limit, prove the source
  of the spec before they stop the agent. A refusal used to come after the stop and left
  the agent down.
- `sac agents resume-rate-limited --switch-account` starts an agent again that a failed move
  left down. The next runs used to skip it, because it had no session any more.
- The agent image needs scitex-stats 1.4.2 or newer: older versions compute wrong
  p-values. It also needs figrecipe 0.57.2, scitex-session 0.9.3, scitex-live-paper
  0.5.72 and scitex-writer 2.60.2. Before, a package index that was some minutes old
  could put an older version into the image without a word.
- The Workspace image needs figrecipe 0.57.2 or newer, which corrects wrong values in
  saved interactive figures, and today's versions of the other SciTeX packages.
- When the database lacks a column or table, `sac agents start` says what is missing,
  which command adds it and who may run it, instead of printing a traceback.
- The database upgrade has a command of its own,
  `python -m scitex_agent_container._state._store_upgrade`. It ends with status 0 when
  sac's tables are up to date, also when a store has no tables yet or belongs to a role
  that this login may not read; it names both. It works for a login that inherits the
  owner's rights without being allowed to `SET ROLE`, and waits at most 2 seconds for a
  lock, because everybody who needs the table waits behind it.
- `sac listen` answers send, spawn and host_exec with status 503 and the reason when the
  database is older than this sac. It was "500 Internal Server Error" without a word.
- `sac agents restart` checks the policy table before it stops the agent. Before, an
  agent was stopped and then not started again when a column was missing.
- A spec that declares `SAC_LISTEN_BEARER` in `spec.env` (any placeholder) starts its agent without the host-wide key of `sac listen`. sac used to overwrite the declared value.
- The lint rule STX-SAC004 no longer stops with a ValueError on Python 3.11 when a
  function holds an f-string with a full-width space or another character that needs
  an escape.

- `sac agents start NAME --dry-run` also shows the command of a TUI agent on a host
  without `apptainer`. Before, it ended without the command and without a word.
- The log of hook events loses no event when several tool calls end at the same time.
  Before, an event could vanish while another one shortened the full log.
- Commands print their result at every log level. With `SCITEX_LOGGING_LEVEL=warning`,
  `sac agents list NAME`, `sac agents tail` and many others printed nothing and ended
  with code 0, and an unknown agent gave code 1 without a word.
- The check of our skill pages runs. It looked for them in `tests/` and was always
  skipped. Twelve pages shared their number with another page and have the numbers 60
  to 71 now; `sac dev skills get` still finds them by the old name. (#1737)
- Removed the CI workflow `spartan-capacity-canary`. It asked for a runner on
  Spartan, and there is none any more.
- Agents never get the Cloudflare Global key, which may do anything on the account.
  They get the scoped token instead. This holds for full scope too, where every
  name in the secret files is passed on.
- The fleet page sends a message only to the agent that is shown. After a click on
  an agent of another host the message box kept the address of the agent before,
  and an answer that arrived late could bring that agent back. The address now
  changes with the selection, and the box is closed for agents of other hosts.
- The fleet page shows what became of a message. Before, it said "completion is
  pending" for ever. Now it asks again for up to 15 minutes and shows that the
  agent has finished, has failed, or has given no result yet. An agent in a
  terminal can only report that it has received the message. The page stops
  asking when you choose another agent or leave the page.
- A test of the message stream that cannot stop now fails after 15 seconds with a
  clear message. Before, it could hold up the whole test run without an end.
- `sac agents health` and `sac agents start NAME --engine KEY` look only at the running
  session to see which engine is in use. Before, a program left from an earlier
  start was counted too, so they could report a wrong engine or refuse the start.
- `sac agents status` no longer shows the Claude account and quota of the host for an
  agent that runs Codex, Hermes or OpenCode. These fields are now empty for it.
- `sac doctor` on a busy host says "drift check timed out" when git is too slow.
  Before, it said that the folder is not a git repository or has no upstream
  branch, which was not true. git now gets 15 seconds instead of 5.
- `sac doctor --strict` also fails when it could not find out whether the local agent
  files are up to date. Before, it reported success.
- Closing a tmux session of an agent no longer kills a whole control group in which
  other programs run too. Before, every pane in a shared group could be
  killed. sac now kills the group only when each process in it is proven to belong
  to the agent, and otherwise says why it did not.
- When a message to another agent got no answer and sac could not tell the operator
  about it, the report is now tried again later. Before, sac counted the failed
  try as done, and nobody was told.
- The documentation says what sac does with an agent's `.mcp.json` (merged with the
  shared one, the agent's value wins) and with links in `to_home/` (replaced by
  the real files). It still described the old behaviour.
- Running the tests no longer writes a `.pth` file into the Python environment.
  Coverage measures child processes by its own setting (`patch = ["subprocess"]`,
  coverage 7.13 or later). You can delete the old file
  `_scitex_agent_container_subprocess_coverage.pth` from site-packages.
- Every row of `sac agents list --json` has `spec_uuid`, the fixed identity of the
  agent. Before, the list did not show it, although two agents on two hosts can
  have the same name. It is empty for an agent that was never started and has no
  `uuid` in its spec.
- `sac install-shell-completion` no longer writes into `~/.bashrc` or `~/.zshrc`.
  It writes one file each for `sac` and `scitex-agent-container` into the folder
  that the shell already searches, also where the rc file is kept in git. For zsh
  it prints the line your configuration needs. Old lines that end in
  `# sac-completion: ...` stay and do no harm; you can delete them.
- `sac dev skills install` puts the skills where scitex-dev looks for them,
  `~/.scitex/skills/agent-container/public/`. Before, they went to the deprecated
  folder `~/.scitex/dev/skills`. It now also links them into `~/.agents/skills`
  and `~/.claude/skills`. `--dest` still installs into a folder of your choice.
- `sac dev skills install` no longer deletes a folder it did not make. Before, a
  folder named `scitex-agent-container` at the destination was removed with
  everything in it. Now the command stops and changes nothing. Copies made with
  `--no-link` carry the file `.scitex-skills.json`, so sac knows them again; move
  an older copy away once.
- Claude Code no longer updates itself inside an agent. Each update put 312 MB
  into the agent's layer and was never used, because the image's version comes
  first. sac had set a variable name that Claude Code does not know.
- `sac agents relocate` takes the sub-agents and long tool results of a
  conversation to the other host. Before, they stayed behind and an earlier
  sub-agent could not be continued.
- An agent that continues a session from outside sac, and a twin, now get the
  sub-agents and long tool results of that session too. Before, only the
  conversation was copied, and earlier sub-agents could not be continued.
- An idle Claude Code agent no longer refuses messages as "mid-turn" while the
  line of a finished sub-agent, `Done (28.8k tokens)`, is on its screen. The other
  way round, an agent whose working line ends in "thinking" is now seen as busy.
- A Codex agent that waits at its question about hooks is no longer reported as
  started. sac still leaves the answer to a person, and now says how to give it.
- An agent starts again after a mount was added below a folder it had created
  itself. Before: "destination ... doesn't exist in container".
- A Codex TUI agent with `subscription.account: openai:*` can be restarted. The
  check before the stop refused the name, although the start accepts it.
- The test suite no longer reads the secret files of the account that runs it. On
  a self-hosted runner it loaded and decrypted them again and again; one test
  file takes 4 s instead of 62 s without that.
- A start is refused when the agent's `settings.json` names a hook script that its
  home does not hold. Claude Code ignores such a hook, so the agent ran without
  that rule and nobody noticed.
- A command sent through `host_exec_local` now passes the hooks that check `Bash`
  commands. They are registered for the tool `Bash`, so the host tool ran past
  all of them. A check that cannot decide refuses the command. What those hooks
  mask in an output is masked in the output of the host as well.
  Claude Code moves an MCP call to the background after two minutes, and its late
  answer reaches no hook. So sac now lets Claude wait for the call
  (`CLAUDE_CODE_MCP_AUTO_BACKGROUND_MS=0` in the agent's `settings.json`; a value
  of your own there wins). Start longer work with `systemd-run --user` instead.

- `sac agents resume-rate-limited --switch-account` does not restart an agent
  because of a limit message from before its last restart. If nobody has spoken
  to that agent since, it is told to go on. A reset such as "Dec 27, 1pm" is read.
- Starting an agent no longer moves other packages' files in `~/.scitex`, and
  two agents can start at the same moment (needs scitex-dev 0.73.0).
- `sac agents relocate` recognises a one-year Claude login on the target host.
  Before, it judged another login file there, or reported one without a date as
  expired since 1970. It also works when run directly on a host, and no longer
  reports an image given by name (`image: sac-base`) as absent.
- `sac agents relocate` finds the conversation of an agent that runs in its own
  git worktree, and puts it where the target host will open it. The agent's
  `memory/` travels too. If the worktree is gone, relocate says so.
- `sac agents start --resume ID` finds a conversation in the agent's own worktree
  or in its overlay. It looked under `spec.workdir` only and refused the start.
- `sac agents relocate` judges unsaved work by the agent's own worktree as well.
  sac's `.worktrees/` folder no longer counts as unsaved work, and unpushed now
  means "on no remote branch". A count that failed is never taken as clean.
- A change to another package's file in `~/.scitex` that stays after the commit of
  a start no longer refuses every start on that host. This happened where a git
  hook marks `*.src` files executable. A start checks sac's own folder there.
- `sac agents relocate` reports the exit status and the last lines of the start
  on the target. It showed `exit 0` and a version warning for a refused start.
- The dry run of `sac agents relocate` asks the target whether its start would accept
  the agent folder. Before, a refusal came only after the agent was stopped.
- `sac agents relocate` moves an agent more than once. It took a finished move for
  one still in flight, so an agent could not move on or back.
- `sac agents relocate` reads the card store from `SCITEX_STORE_DSN`, also in
  `spec.env`. It knew only the older `SCITEX_CARDS_DB`.
- An agent with `claude.account` reads its own role, skills and settings, and
  keeps its own conversations, once `sac accounts add-token NAME` has stored a
  one-year token for that account. Without one, or with no login setting, Claude
  uses the login folder instead; sac now says so at start.
- `sac agents restart` returns once the agent can take a message, like `start`.
  A message sent right after a restart could be refused. The JSON output has a
  new field `accepts_messages`.
- `sac agents start --dry-run` leaves no secret on disk. It had left the
  agent's GitHub token, API key and other logins in the agent's folders, also
  for agents that were never started. Files that were there before keep their
  content. To remove what earlier dry runs left, delete `home/.env` and
  `secret-env/` in the runtime folder of an agent that is not running.
- An agent no longer stays at Claude Code's notice about the new autocompact
  default. sac closes it without changing the setting.
- A sealed run (`spec.sandbox`) no longer gets sac's own hooks and status line.
  sac is hidden there, so each of them failed on every tool call.
- An agent in a git worktree no longer waits at its first start for an answer
  about CLAUDE.md imports.
- Codex agents read their own role and helper agents. `to_home/.codex/AGENTS.md`
  and `to_home/.codex/agents/` reached the container, but Codex looks in the
  folder sac names with `CODEX_HOME`, so it never saw them.
- A restarted headless agent uses the packages of a new image. sac took a
  process number from inside the old container for a running agent and refused
  to clear the outdated copies in the agent's own layer.
- `sac agents start` right after a stop starts the agent. While the old
  container was still unmounting, which takes minutes on a busy disk, it said
  "already running" and launched nothing. It now waits up to 180 s, and fails
  with the reason if the container is still there. `sac agents restart` waits
  the same way instead of force-killing the container.
- Claude TUI agents also pass the trust question in a git repository, where
  Claude Code now writes "Yes, I trust this repository". A first start in such a
  folder waited at that question until it timed out.
- `sac agents send` reports a turn that a busy terminal agent refused. It used to
  say "accepted, do not resend" although nothing was queued.
- `spec.container.network: none` and `bridge` are refused. They were accepted
  but never applied, so the agent kept full network access. Use `spec.sandbox`
  for an agent without network access.
- Agents start again on accounts without a 5h usage window. The usage API now
  answers `"five_hour": null` and reports weekly limits only; the quota cache
  treated that as a failed reading, dropped the 7d figure as well, and
  `sac agents start` refused with "quota unknown". A missing 5h window is now
  stored and shown as unknown (never 0%); a missing 7d figure still fails.
- The first start of an agent whose worktree does not exist yet works again.
  The early worktree check pointed the agent at the planned worktree before it
  was created, so provisioning failed with "git inspection failed ... No such
  file or directory".
- A start is no longer stopped because of an earlier start: the launch check
  read an old apptainer FATAL from the append-only `stdout.log` and killed a
  container that was booting. Each launch now writes a marker and only the text
  after the last one counts.
- Claude TUI agents pass the current folder-trust question. Claude Code now
  preselects "No, exit" in a menu without numbers; sac moves to "Yes" and
  confirms only once the screen shows it selected.
- `sac agents create` writes a spec that can start: the minimal template now
  mounts the agent's workdir, and the account list is read from the store that
  `sac accounts` uses instead of a folder that does not exist.
- `sac agents check` reports a workdir that `start` would refuse, such as a
  folder that is not a git repository. It said "Ready to deploy" before. `start`
  now names the remedy in one line instead of a traceback.
- Codex agents start in sac's own worktrees. The trusted folder was passed as
  part of a setting name, which Codex splits at dots, so it exited on every
  path with a dot such as `.worktrees/`.
- Headless Codex agents continue their conversation after a restart. The
  runner did not record it, so every restart began a new one.
- Codex agents on a ChatGPT subscription no longer receive the host's
  `OPENAI_API_KEY`, which Codex could have used instead of the subscription.
- A Codex agent that fails to open reports what Codex printed, not only
  "Broken pipe".
- Sealed runs (`spec.sandbox`, `sac sandbox exec`) can no longer look up names
  through the host. On hosts with systemd-resolved, Apptainer mounted its socket
  into the container, which answered for any name despite the closed network.
- An agent can continue a Claude session that was started without sac: set
  `spec.claude.session: resume` and `resume_id`. The first start copies the
  transcript from the host user's `~/.claude/projects`; the original is kept.
- sac no longer presses Enter on Claude's menu for a session of another account,
  whose first row quits. Rows of menus sac does not know are no longer taken for
  unsent text.
- A headless Claude agent's reply belongs to the message it answers. When Claude
  had also run a turn of its own, such as after a restart that ended background
  commands, the sender got that turn's (often empty) text. Needs a new image.
- Stopping a headless agent waits up to 10 s for its process to exit. A restart
  could start the new container while the old one was still shutting down.
- `sac agents restart` no longer reports a good restart of a headless agent as
  failed ("did NOT cycle"). It took the heartbeat that the old process writes
  while shutting down for proof that nothing had changed.
- `sac agents create` declares `to_home_layers`, so a new spec no longer
  starts with a warning that it must be migrated.
- `sac agents check` no longer says "Ready to deploy" when the workdir is
  missing on this machine or is not mounted into the container.
- `sac agents start` says a headless agent is ready only once its message
  port accepts connections, so a message sent right after it is not refused.
- Codex agents on one OpenAI account share one login file. Each start used to
  copy the login, and because a Codex refresh token works once, the first
  agent to renew it logged the others out. An agent's own newer copy is saved
  to the account store on its next start. Sessions stay with the agent.
- `sac agents tail` honours `SCITEX_AGENT_CONTAINER_RUNTIME_DIR`.
- `sac agents send` to a headless agent no longer reports an error after the
  agent received the message. The headless runner now answers `POST /v1/turn`
  with the HTTP 202 receipt every sender requires, serves
  `GET /v1/exchanges/<id>` with the delivery status and the reply, and accepts
  `exchange_id` on a retry without running the turn twice.
- `sac accounts probe-api-keys --restart-capped` restarts an agent once for one
  used-up quota. Before, one probe without an answer made sac forget that it had
  already restarted the agent, and the agent lost its conversation again and
  again until the quota was reset.
- `null` in an agent's `to_home/.mcp.json` removes a server, or a key such as
  `env`, that the shared `.mcp.json` gives it. Before, the `null` itself was
  written into the agent's file.
- The warning that an agent overrides a shared MCP setting names the server and
  the key only. Before, it also wrote the old and the new value to the log, and
  such a value can be a token.
- `sac ci explain` (and the old `sac ci why`) no longer says "no failures" for a
  run that failed, was cancelled or is still going but has no failed job. It ends
  with an error that shows the state and the link of the run.
- Messages about starting and stopping agents go to stderr also when another
  program uses sac as a library. Before, they went to stdout if that program
  sent its own log there. They are still written to the log files.
- The release workflow accepts only a `vX.Y.Z` tag as the typed version. Before,
  it ran shell commands that were typed into that field.
- Messages about environment variables and settings no longer show their values,
  because a value can be a token or a password. This covers overridden fleet
  defaults, a setting that two `to_home` layers define differently, a value with
  an unexpanded `${VAR}`, and misplaced `raw_args`. They show the name only.
- The log line about a stopped leftover MCP server names the program and its
  module or script. Before, it showed all arguments, and one can be a token.


## [0.47.2] - 2026-12-24

0.47.1 was tagged but never published; this release replaces it.

### Fixed

- The agents page follows its operator lists everywhere. Behind a host's login
  it is only for the names in `SCITEX_AGENT_CONTAINER_LIFECYCLE_OPERATORS` or
  `SCITEX_AGENT_CONTAINER_CROSSHOST_OPERATORS`; an empty list admits nobody.
- The release check no longer refuses a release because develop has moved far
  ahead of it.

## [0.47.0] - 2026-12-15

### Added
- `model_reachability`: whether an agent's harness can reach its model
  endpoint, so a runner can release a slot instead of waiting out a budget
  when the endpoint disappears (tunnel down, serve job ended). Read from the
  harness's own log (Hermes `logs/agent.log`): `state` is `unreachable` when
  the latest main-loop model event is "API call failed after N retries" with a
  connection-type error and no call has succeeded for the grace period
  (default 120 s); `ok` when the latest call succeeded or the endpoint itself
  answered with an error; `unknown` (with `reason`) for other harnesses, no
  log, no call yet, or a failure still inside the grace. Counts
  (`successful_calls`, `failures`, `connection_failures`), first/last event
  times, `last_error_at` and `error_type` come with it; never log text, prompts
  or keys. Exposed as `model_reachability` in `sac agents status <name>
  --json` (new `--reachability-grace SECONDS`) and in a sealed run's
  `outcome.json` at finalize (no grace: the run is over), which now also
  records `harness` at start.

### Changed
- Internal split for the 512-line module limit: `_lifecycle/_status.py`'s
  fleet fallbacks moved to `_lifecycle/_status_fleet.py` and
  `cli_pkg/status_cmds.py`'s render helpers to `cli_pkg/_status_render.py`;
  both are re-exported from their old modules.

## [0.46.0] - 2026-12-15

### Added
- A provider can declare request fields its server does not support, and the
  harness never sends them: `provider.omit_request_fields: [reasoning_effort]`
  (also accepted on a v4 `available_engines.<key>.endpoints.<protocol>`
  entry). For Hermes on an OpenAI chat-completions `base_url`, SAC renders
  `model_overrides.custom.<model>.supports_reasoning: false` and leaves
  `reasoning_effort` out of the goal judge, so neither the agent nor the judge
  puts any reasoning field on the wire from the first request on and the
  server's default applies. Before, Hermes sent its default `medium`, a server
  whose model accepts a narrower vocabulary answered HTTP 400, and only the
  retry went out without the field. Verified by running the agent image's
  Hermes against a request-capturing server
  (`tests/integration/test_hermes_omit_request_fields_wire.py`). An unknown
  field name, a native `hermes_provider`, a `/responses` endpoint, an engine
  `reasoning_effort` beside the omission, or two failover routes disagreeing
  about one model are load errors, never silent no-ops.

## [0.44.0] - 2026-12-15

### Added
- A sealed run's `outcome.json` now records which model actually served it,
  not just the engine name. At run start SAC asks the provider
  `GET <base_url>/models` once from the host side (a `base_url` naming an
  `egress.forward` listen address is probed at the forward's `to`), with the
  key in the `Authorization` header and a 10 s timeout, and writes
  `served_model: {probed_at, base_url, models: [{id, root, max_model_len,
  owned_by, created}], identity, errors}`. The optional provider field
  `identity_file` names a host JSON file the serving side publishes (model
  revision, serve job id, container digest, ...); its parsed content and
  sha256 go into `served_model.identity`. Keys named as a key, token, secret
  or password (whole words, any spelling: `api_key`, `apiKey`,
  `access_token`) are stripped and listed; `key_file` (a path) and counts
  such as `max_tokens` are kept. A failed probe or a missing file is an `errors` entry, never a
  refused start. The key value never appears in the record.

## [0.43.0] - 2026-12-13

### Added
- Sealed runs can reach a plain-HTTP endpoint on the host, such as a
  self-hosted OpenAI-compatible model server behind a loopback tunnel
  (`http://127.0.0.1:18780/v1`). Declare it in `spec.sandbox.egress.forward:
  [{listen: 127.0.0.1:3129, to: 127.0.0.1:18780}]`, or pass
  `sac sandbox exec --egress-forward 127.0.0.1:3129=127.0.0.1:18780`. The
  in-container gateway serves `127.0.0.1:3129` and sends each connection to
  exactly that target as a `CONNECT` through the host proxy. The proxy
  decides on and logs every connection (`egress_allowed.jsonl`,
  `"forward": true`). `to` must be an IP literal, so no name is resolved and
  DNS rebinding cannot move the target. Other ports, other spellings of the
  address and absolute-form requests are refused and logged. A forward
  target's host port is never opened as a loopback mirror. The model key
  still travels only as `env.model_key`. `egress.allow` may be empty when a
  forward names the endpoint. See `docs/sandbox.md` "Plain-HTTP endpoints".

### Changed
- `netgw`'s pure packet and `/proc` parsing moved to `_sandbox/netgw_wire.py`.
  `netgw` loads it by path from the run's read-only `bin/` directory.

## [0.42.4] - 2026-12-04

### Fixed
- A host that mounts the Django app without `SCITEX_AGENT_CONTAINER_API_URL`,
  where nothing listens at the built-in default address, no longer answers
  `/api/fleet` with 502. The host logged that as a server error and mailed its
  admins on every page load. `RemoteFleet` now records whether its URL was
  configured; a refused connection at the default address raises
  `FleetNotConfiguredError` (a `FleetUnavailableError` subclass). `/api/fleet`
  answers 200 `{"ok": false, "state": "not_configured"}`, and the fleet page
  shows "Agent Container is not configured on this server." with no Retry and
  no further polling. A configured listener that is down still answers 502
  (#1826).

## [0.42.3] - 2026-12-03

### Fixed
- Write the agent's board identity (`SCITEX_CARDS_AGENT_ID`) into the Claude
  settings `env` block whenever sac prepares a workspace or container `$HOME`
  (`setup_settings_json`). Until now the identity reached only the process
  sac launched (apptainer `--env`, or the tmux runner's env). A `claude`
  restarted or resumed by hand in the workspace, and every Bash tool shell,
  hook and subagent of it, had no identity, so scitex-cards refused every
  write with "creator unresolved". Claude Code applies settings `env` to all
  of these, whoever launched it. The value follows the container launch's
  precedence (raw_args `--env` > `spec.env` > legacy name > agent name).
  Subagents share the parent's identity. The key survives
  `cleanup_settings_json` (#1822).

### CI
- Pin the shared `scitex-ai/.github` workflows to `7dcc970`. Its pytest
  route adds the `docker` capability label to postgres-service legs, so they
  no longer land on docker-less runners (compute-01) and fail with
  `docker: command not found` (#1823).

## [0.42.2] - 2026-11-29

### Security
- Stop copying the whole `$HOME/.env` into sac's process environment when
  a provider or engine key is resolved (scitex-config#47). Before this
  release, `provider_env_flags`, `openai_env_flags` and the engine-honour
  token check called `scitex_config.load_dotenv(dotenv_path=$HOME/.env)`,
  which exported every variable in that file, unrelated credentials
  included. Every tmux pane, container and probe sac spawned afterwards
  inherited them. With scitex-config 0.4.x the same call also raised
  `FileNotFoundError` when `~/.env` was missing. The new
  `config._host_env.resolve_host_env(name)` reads only the named variable
  with `scitex_config.read_dotenv`, treats a missing `~/.env` as a no-op,
  and exports nothing. Precedence is unchanged: shell export, then
  `$HOME/.env`, then empty (which still fails loud). Requires
  `scitex-config>=0.4.0`.

### Fixed
- Qualify the GUI and development extras with SDK 0.3.26 (exact pin) so they
  resolve with Hub's cohort, which now requires `scitex-sdk>=0.3.26`. SDK
  0.3.26 is additive (host storage gate, API operation/serving/MCP layer) and
  changes no GUI shell, app header, embed launcher, CSS or JavaScript the
  dashboard renders.
- The store leak-guard test accepts scitex-dev's refusal of an unset store
  DSN on hosts that manage a shared-store node (self-hosted CI runners), so
  the matrix no longer fails there for a reason unrelated to sac.

## [0.42.1] - 2026-11-20

### Fixed
- Qualify the GUI and development extras with SDK 0.3.25 so they resolve with
  Hub's authenticated project and LivePaper integrations. The loopback SSH test
  uses the test environment's Python on minimal container images.

## [0.42.0] - 2026-11-19

### Added
- `sac sandbox exec` — a sealed run of a PLAIN COMMAND (no agent harness,
  no model key): `--image SIF --run-root DIR --timeout S [--egress-allow
  H:P ...] [--bind SRC:DST[:ro|rw] ...] [--env-allow NAME ...] [--size-mb N]
  [--after archive|remove] [--name N] [--pwd DIR] [--dry-run] -- argv...`.
  Same guarantees as a sealed agent (`spec.sandbox`): `--network none` +
  the allowlisting egress proxy (empty allowlist by default: no egress at
  all; allowed/blocked logged), env seal (only `--env-allow` names from the
  caller's env plus `LANG`/`TERM`; dropped NAMES recorded), a fresh writable
  layer per run on durable disk (`/tmp` roots refused), and
  `out/outcome.json` (timestamps, exit, image sha256, SAC version, env
  names, egress summary, files written; `kind: "command"`). Nothing of SAC
  is mounted. stdout/stderr stream to the caller and are kept in
  `out/stdout.log` / `out/stderr.log`; sac exits with the command's status
  (124 on `--timeout`, recorded as `exit.timed_out`); a SIGINT/SIGTERM to
  sac is forwarded and recorded as `exit.stopped_by: "caller"`. Reuses the
  sealed-run machinery: `_run.prepare_run_dir` / `finalize_run` (split out
  of `begin_run` / `end_run`), `_argv.run_flags` (split out of
  `sandbox_flags`) and `_supervisor.supervise` (split out of the supervisor
  entry point, with a deadline, a stdout/stderr tee and caller-stop
  attribution; watchers moved to `_sandbox/_watch.py`). Closes #1793.

## [0.41.0] - 2026-11-19

### Added
- `spec.mcp_servers.<name>.inherit_env` — per-entry control of which agent
  env an MCP server receives. `true` (default) keeps today's behaviour;
  `false` gives the entry ONLY its own `env` (no `spec.env` bake into
  `.mcp.json`, no Hermes launch-env refill, no SAC-generated `PGPASSFILE` /
  pgpass materialization); a list of env names is an allowlist. The key is
  validated at load and never reaches the harness's own MCP config. A sealed
  spec whose `spec.env` carries `SCITEX_STORE_DSN` can now declare a
  store-free MCP server: it no longer needs a host `.pgpass` row and passes
  the Hermes credential check, which applies only to entries whose final env
  holds a PostgreSQL DSN. `sac agents explain` lists each entry's mode and
  the env NAMES it receives (never values).

## [0.40.3] - 2026-11-19

### Fixed
- A sealed run's supervisor could record a stop that arrived while the
  container was still being launched without forwarding it, leaving the
  container running until the pane teardown killed it. The signal mask that
  deferred such a stop is per-thread, and the supervisor's helper threads
  could take the signal. A stop that lands before the container exists is
  now delivered to it as soon as it starts.

## [0.40.2] - 2026-11-19

### Security
- Sealed Claude Code, Codex and OpenCode TUI panes now start their agent
  tree under the control-plane mask (`_sandbox/_hide`), as Hermes already
  did: the agent can no longer list `/state/<name>`, read secret files
  there, run or import SAC, or see outer processes. The list of hidden
  paths is shared by every harness (`_sandbox/_mask`) and now also covers
  the run's proxy/ingress socket directory.
- Sealed `startup_commands` run under the mask too (previously before it):
  inside the pane's mask for Claude Code / Codex, in their own masked shell
  before the owner for Hermes / OpenCode. Behaviour change for sealed
  Hermes / OpenCode runs: variables EXPORTED by `startup_commands` no longer
  reach the harness (filesystem effects still do); pass values through
  `env.allow` / `apptainer.env` instead.
- Coverage: the mask on sealed Hermes runs is verified by a real
  `sac agents start` end-to-end run; on Claude Code / Codex / OpenCode it is
  verified by live in-container probe tests only, not by a real harness run.
- SAC code started inside a sealed container (the Hermes and OpenCode
  owners) no longer imports from the working directory or `PYTHONPATH`
  (it starts isolated from the launching installation instead of with
  `python -m`). Unsealed launches are unchanged.
- A sealed Claude Code / Codex / OpenCode spec that declares the
  `server:sac` channel is refused (SAC is hidden from a sealed agent).

### Fixed
- A sealed Claude Code / Codex / OpenCode run's `outcome.json` is finalized
  with SAC stop attribution even when the pane teardown check is slow or
  fails (layers deferred until a verified teardown), matching Hermes.
- `spec.available_harnesses.hermes.yolo` is accepted by the spec validator
  (the loader read it but the validator refused it); it must be a boolean
  and is refused on non-Hermes harnesses.

## [0.40.1] - 2026-11-19

### Fixed
- Sealed runs stopped by `sac agents stop` are now attributed to SAC in
  `outcome.json` (`exit.stopped_by: "sac"`, request time) whatever exits
  first. The pane teardown signals every process group; a harness that
  handles SIGTERM could exit 1 before the supervisor saw its own signal, so
  the record showed a plain `code: 1`. SAC now writes a stop-request marker
  before tearing the pane down.
- A sealed Hermes run's `outcome.json` is finalized even when the pane
  teardown check is slow or fails under load (previously a second
  `sac agents stop` was needed). The record is closed with the stop
  attribution; the run's layers are kept (`layers.deferred`) until a later
  stop or start can verify the container is gone, then removed or archived.
- Removing a sealed run's layers no longer raises `TypeError` on Python
  3.11 (the 0.40.0 code used an `rmtree` keyword that exists only on 3.12+).

### Security
- `POST /v1/host_exec` authorization trusted a caller identity supplied in
  the request instead of one bound to the authenticating credential (the
  listen bearer is host-wide, so it does not identify an agent). sac now
  mints a per-agent token at every real agent start (stored server-side as
  a SHA-256 only, under `<runtime dir>/.agent-tokens/`), delivers it to the
  container as `SAC_AGENT_TOKEN` through the existing 0600 secret env-file
  (and the Hermes profile env), and the in-container client presents it in
  the `X-SAC-Agent-Token` header. host_exec takes the caller from that
  token; a body `caller` that disagrees is refused and audited. `sac agents
  explain` / `--dry-run` never rotate a running agent's token.
- Migration: agents started before this release receive their token at
  their next normal start. Until then host_exec still accepts a bare body
  `caller`, but logs each such call at WARNING and records it in
  `host_exec.log` with `"identity": "name-claimed (legacy, unauthenticated)"`
  (token calls record `"agent-token"`). Set
  `SAC_HOST_EXEC_REQUIRE_AGENT_TOKEN=1` in the `sac listen` environment to
  refuse name-claimed calls. The default will flip to refuse once the fleet
  has restarted onto token-carrying launches (no `name-claimed` lines left in
  `host_exec.log`).
- Sealed runs (`spec.sandbox`): a sealed Hermes agent could see SAC's own
  control-plane state and installation. The in-container owner now starts
  the agent tree in a nested namespace that hides the per-agent state dir,
  the launching SAC installation and the image's SAC, shows the agent only
  its own processes, and hands the gateway its API key outside any
  environment the agent can read. No SAC CLI is put on a sealed agent's
  `PATH`, and a SAC MCP server is refused for a sealed agent
  (docs/sandbox.md). Every process SAC starts on the agent's behalf runs
  isolated from the working directory and `PYTHONPATH`, so nothing the
  agent writes can be imported by a process that still sees those paths.

## [0.40.0] - 2026-11-19

### Added
- `spec.sandbox` — sealed runs (docs/sandbox.md). Egress allowlist
  (`--network none` + an in-container user/net-namespace gateway whose only
  way out is a host-side CONNECT proxy; blocked and allowed attempts logged
  as jsonl, no host iptables/netns/sudo), an environment seal (explicit names
  + ONE model key; fleet env, fleet binds, host `~/.claude` projection and
  launching-venv skills never reach the agent; apptainer is started with a
  minimal process env), a fresh per-run writable layer on durable disk
  (directory overlay, `$HOME`, `/tmp`, `/uvwork`, the whole run dir capped by
  a `run.size` watchdog; removed or archived afterwards) and an atomic per-run `outcome.json` (timestamps, exit status,
  image sha256, SAC version, env names, egress summary, token usage, files
  written, plus tool calls and files read from the harness transcript). A sealed
  agent gets no builtin sac MCP / `server:sac` channel. Loopback listeners are mirrored to the host so host-side RPC
  (Hermes' TUI gateway) keeps working.

### Fixed
- Starting an agent no longer edits its committed spec (#1777). The start
  path stamped a missing `spec.uuid` into `spec.yaml`, which left the spec
  authority dirty and made the NEXT start refuse; the start path now keeps
  the uuid in the agent's runtime state dir (`<state>/spec_uuid`).
  `sac agents create` still writes `spec.uuid`.
- Sealed (sandboxed) solver agents no longer receive SAC's fleet-default
  binds: the jail checked only spec binds, so `~/.scitex/cards` (rw) and host
  `/tmp` reached every solver.

## [0.39.7] - 2026-11-19

### Fixed
- Authoritative heartbeat leases are recorded again (#1775). Since 0.39.6
  every renewal was dropped with
  `KeyError: 'heartbeat_session_jsonl_delta_bytes'`: the writer mapped
  `session_jsonl_delta_bytes`, `subagent_jsonl_delta_bytes`,
  `nonce_challenge` and `nonce_echo` to columns that neither `instances`
  schema declared. The heartbeat field set is now declared once, in
  `_state/heartbeat_columns.py`; the writer map, optional-field set,
  `ALLOWED_FIELDS`, `_store_plugin.INSTANCES`, `instances_schema()` and
  `HEARTBEAT_LEASE_FIELDS` all derive from it. The byte deltas are REAL and
  the nonces TEXT, all optional LAST_WRITER_WINS DATA columns.
  `heartbeat_progress_seq` is now written, so the progress-sequence
  regression check against the previous beat can run.

### Deploy
- On managed PostgreSQL, provision the four new nullable `instances` columns
  before any host runs 0.39.7:
  `provision_store_acl(host_store(pkg='scitex_agent_container', name='instances'), instances_schema())`
  as a member of the owner role. Older versions ignore the extra columns.

## [0.39.6] - 2026-11-18

### Fixed
- Authoritative heartbeat leases are recorded again for writers that are not
  enrolled in the nonce-challenge protocol. The `instances` row builder
  indexed the optional `nonce_challenge` / `nonce_echo` (and other optional)
  fields as required, so every unenrolled renewal raised
  `KeyError: 'nonce_challenge'` and was dropped. `sac listen` logged this as
  "diary instance-heartbeat write failed". Absent optional fields are now
  stored as `None`, which also clears a stale challenge. The heartbeat half of
  `state_store_instances` now lives in `state_store_instances_heartbeat`
  (names are re-exported).
- The shipped `sac-listen.service` template now runs `sac listen start --yes`
  instead of the deprecated bare `sac listen`.

## [0.39.5] - 2026-11-17

First published 0.39.x release. It ships everything listed under 0.39.0–0.39.4.

### Breaking (since 0.39.0)
- `sac listen start` requires `--yes`/`-y` (cd27d056). A systemd unit or
  drop-in whose `ExecStart` runs `sac listen start ...` without `--yes`
  crash-loops after upgrading with "Listener start requires --yes/-y"
  (exit 2). Add `--yes` to every such `ExecStart`, including bind-overlay
  drop-ins. Bare `sac listen` (deprecated) still boots without it.

### Fixed
- Release docs (`CONTRIBUTING.md`) now say to tag the `develop` merge commit
  and promote to `main` afterwards. The release proof only publishes tags on
  `develop` history, so tags cut on `main` merge commits built and then failed
  at publish.

## [0.39.4] - 2026-11-17 (tagged, not published)

### Fixed
- Relocation rejects boolean `exit_code` values in host-exec JSON on both the
  local argv and remote probe paths; `true`/`false` were accepted as measured
  statuses because `bool` subclasses `int` (#1758).
- Test suite's subprocess-coverage `.pth` hook now actually starts coverage in
  child interpreters (site executes only `import` lines) (#1757).
- Release proof now admits the reviewed CLI-vocabulary packaging
  (`.scitex/dev/cli-audit-dict.yaml`, sdist identity force-include + wheel
  `_cli_audit_dict.yaml`) added in 5a0c3eea. The proof's literal reviewed
  packaging shape was not updated with it, so every 0.39.x build failed with
  "reviewed SAC sdist selection changed" and nothing after 0.38.4 published.
  `release-identity.py` is split into by-path siblings (`release_metadata`,
  `release_archive`, `release_payload`).

## [0.39.3] - 2026-11-17 (tagged, not published)

### Fixed
- `stop()` for tmux sessions now waits for the session to disappear before
  reporting, so `sac agents stop/restart` no longer reports a failed stop on a
  busy host when the stop actually worked (#1755).
- Test suite no longer depends on host speed or ambient credentials: readiness
  waits use wall-clock deadlines sized for a loaded CI runner (#1756, #1759,
  #1760, #1761), and the send-preflight expiry tests clear `ANTHROPIC_API_KEY`
  / `SAC_ANTHROPIC_API_KEY` so the selected credential file decides (#1762).
  These flakes kept 0.39.2's release gate red.

## [0.39.2] - 2026-11-17 (tagged, not published)

### Fixed
- Release build witness recognises the shared pytest-matrix leg names
  (`test / pytest-matrix-on-ubuntu-py3.X`) and now also proves the run used
  the callee revision pinned in the release workflow at the released commit.
  0.39.1 was tagged but never published: its tests passed, then the build
  refused them under the old inline leg names.

## [0.39.1] - 2026-11-16 (tagged, not published)

### Fixed
- Release test gate now calls the shared organization pytest-matrix at the same
  pinned revision as `ci.yml` (one CI SSOT); the in-repo SIF runner had drifted
  and blocked every release from 0.38.4 to 0.39.0. A manual dispatch must run on
  the tag it publishes.

## [0.39.0] - 2026-11-16

### Added
- `sac config show|deploy|check|import`: harness-neutral agent config
  (`~/.scitex/agent-container/.agents`, project layer wins) rendered into
  Claude Code's native `~/.claude` / `<root>/.claude`; `AGENTS.md` is the only
  instruction file (ADR-0033). Deploy backs up, never deletes.

### Fixed
- Require explicit approval for peer-token CLI writes; add token-free argument
  previews and JSON metadata while preserving containment and idempotent removal.
- Accept standard `--yes/-y` approval spellings for agent reconciliation
  while retaining `--apply`, preview defaults and existing restart guards.
- Add offline registry registration previews and require explicit approval
  before accessing the routing store; retain backend conflict checks.
- Expose root diagnostics as `list-ports`, `list-versions` and
  `show-provenance`; retain hidden legacy aliases with warnings on stderr.
- Forward service/timer status JSON through the installed scitex-dev backend,
  refusing undeclared JSON capability; add grammar-derived job command examples.
- Add an offline `a2a revoke --dry-run` plan and require `--yes` before
  withdrawing an explicit directed grant; preserve reverse grants and history.
- Require `accounts resume --yes` before removing a local pause record; keep
  `--dry-run` read-only even with approval and preserve unpaused no-op behavior.
- Expose CI inspection as `ci explain`, `ci list-runners` and `ci list-blocked`;
  retain hidden deprecated `why`, `runners` and `blocked` aliases with unchanged
  read behavior and JSON output.
- Expose read-only role/grant/quota discovery as `agents list-roles`,
  `a2a list-grants` and `accounts get-quota`; retain hidden deprecated aliases for existing scripts.
- Reserve the unspent 0.38.7 version for these pending changes.
- Preserve lazy command enumeration and custom command lookup through the console
  bootstrap facade. External CLI auditors can discover the Python API and MCP
  interfaces without invoking the console wrapper; execution still uses the
  existing source-authority guard and pre-Click processing.
- Contain peer-token reads, writes and CLI removal to validated single host
  identifiers; reject token-file symlinks while retaining directory symlinks.
- Use exclusive private staging files for atomic token writes so a predictable
  temporary-path symlink cannot redirect credential output.

## [0.38.6] - 2026-11-02

### Fixed
- Read status session identity through the selected runtime's ownership proof,
  including Hermes container/host aliases. Keep status and activity available
  with explicit unknown session evidence when proof fails. Passive status reads
  no longer activate the Hermes renderer to inspect optional clarification state.
- Stop CI and release qualification when the full declared dependency install
  fails, rather than retrying with reduced extras. Use the reviewed shared
  installer with a fresh private package cache for each job, and honor the
  repository's bounded worker setting.
- Resolve the scientific umbrella, staged SAC and staged Cards together with
  dependency checking enabled. Refuse an image whose installed requirements
  conflict. The scientific layer requires the compatible scitex 2.30.9 cohort
  to be published before building; CLI/base publication is independent.
- Install the ZIP extractor required by Puppeteer before browser downloads.
  Reject missing browser executables and require both stable browser paths to
  launch headlessly before accepting a base image. Keep the browser cache outside
  the private build home so the non-root agent can use those executables.
- Keep both dashboard message composers on the current page when Enter or
  Ctrl/Command+Enter submits. Shift+Enter inserts a newline. Preserve the draft
  and show inline errors after refusal or uncertain transport; do not blindly
  resubmit an identical uncertain dispatch. Refresh dispatch IDs after confirmed
  success, while treating IDs as correlation rather than durable deduplication.
- Forward supported local messages through the authenticated listener proxy
  instead of dialing host-loopback bridges from the web container. Report
  canonical acceptance as pending completion. Retain the explicit HTTP 409
  refusal and Cards guidance for unsupported cross-host dashboard messages.
- Keep fleet tables, notices, Details panels and message content square,
  matching the shared content style.
- Fit fleet panes and composers to the shared workspace viewport, preserve SDK
  phone pane visibility, and honor host dock clearance. Keep injected Details
  fragments at their natural height rather than applying full-page sizing.
- Content-version leaf static assets so source updates invalidate cached styles
  and scripts without requiring a package version change.
- Preserve the fleet project-label fallback. Include pagehead spacing and the
  correction for multiline template comments from the superseded 0.38.5 preview.
- Read only the Hermes replay watermark after slash commands, avoiding retained
  event downloads that exceed the WebSocket frame limit on long runs. Omit
  gateway bearer queries from command and message connection errors.

### Changed
- Adopt the SDK keyword-filter field with its leading icon, keyword placeholder,
  and muted Ctrl+K/Esc hint. Escape clears the field and releases focus. Pin both
  GUI and development dependencies exactly to SDK 0.3.17 so this renderer and the
  shared header and scope contracts resolve consistently.
- Expand packaged Hermes skill 47 with the generalized source, host symlink,
  to_home, overlay, generated home, Apptainer, project, and fleet checklist.
  Skills 48 and 49 document main/judge availability preflights, subscription
  errors, existing bounded quota-restart behavior, and safe credential handling.
  These are troubleshooting and resolution guidance, not a new quota engine.

## 0.38.5 (unpublished preview, superseded by 0.38.6)

- Previewed exact GUI/dev SDK 0.3.16 pins for the shared scope capability contract;
  the combined 0.38.6 candidate supersedes those pins with SDK 0.3.17.
- Added fleet pagehead spacing and prevented multiline template-comment leakage
  (PR #1694); these changes are included in 0.38.6.

## [0.38.4] - 2026-11-01

- Remove the expired `sac dev systemd` compatibility group; use `service` or `timer` for the declared job kind. The original retirement deadline remains enforced.
- Refuse managed CCT startup when its configured state root contains a dangling symlink, before probing health or spawning a child.
- Update README, worktree-GC instructions, and owning skills for the supported CLI and CCT readiness checks.

## [0.38.3] - 2026-11-01

- Keep restart diagnostics on the canonical scitex-logging format: importing MCP helpers no longer attaches a second timestamped console handler.
- Use the shared stderr diagnostic channel for rotation audits and canonical logging configuration for foreground commands.
- Distinguish optional missing secret slots and unverified shell-expression differences from actionable explicit missing names and conflicting literals.
- Preserve explicitly configured native Hermes hooks when regenerating model profiles.
- Require scitex-logging 0.2.4 and document/test restart output and warning classification.

## [0.38.2] - 2026-10-31

The unpublished 0.38.1 candidate was superseded before deployment.

### Fixed
- Resolve API-key probes through the same sourced secret pool as launch so a
  rotated key in an authored secret file overrides stale inherited values.
  Report provider-confirmed key expiry separately from quota exhaustion.
- Keep Hermes goal judging aligned with named custom-provider credential-pool
  rotation, and recover subscription-required 403 responses through the pinned
  Hermes runtime. Pause guidance now names the active profile.
- Require separate main-model and judge inference proofs before replacing a
  running Hermes process; reject error envelopes returned with HTTP 200.
- Read current API-key credential-store envelopes and provider quota windows.
  The optional quota-recovery sweep fresh-restarts running configured-slot
  consumers only after successor preflight, with persistent debounce and at
  most two restart attempts per pass.

### Added
- Audited installed-package skill projections through the scitex-dev dispatcher,
  respecting package opt-outs and SAC exclusions inside generated Hermes homes.
- Source-backed profile-resolution and model-availability skills, corrected image
  build guidance, and executable offline documentation examples in daily CI.

## [0.38.0] - 2026-10-26

### Added
- **Immutable per-spec identity (`spec.uuid`).** Minted at
  `sac agents create`, backfilled first-seen-stable; `instances` rows
  carry it as an immutable `spec_uuid` field. The directory-derived
  name stays the mutable label. New `resolve_live_by_name`: one live
  row resolves, one live + stale rows resolve live with a
  misalignment hint naming the exact per-stale-host cleanup, two live
  claimants stay fail-closed (`DualLiveClaimants`).
- **Fleet DM composer sends in place.** Enter-to-send POSTs via fetch
  (`Accept: application/json`, new JSON branch in `message_action`)
  so the fleet page is never left for the agent detail redirect;
  failures fall back to the native submit and its notice banner.
- **Details tabs follow the shared SDK contract.**
  `stx-content-tabs` values: 13px labels, underline-only accent
  selected state, no box, no uppercase.

### Fixed
- **Cross-host ssh multiplexing on long runtime roots.** OpenSSH
  appends a random `.<16>` master-listener suffix, so `ssh-cm/%C`
  cost dir+1+40+1+16 — compute-03's 58-byte runtime dir totaled 116B
  > 107B `sockaddr_un`, breaking every cross-host lane with
  `unix_listener: path ... too long`. Resolution now prefers
  `$XDG_RUNTIME_DIR/sac-ssh-cm` when the runtime dir does not fit the
  suffix-aware budget, then multiplexing-off; explicit pins stay
  verbatim.

## [0.37.0] - 2026-10-25

### Added
- **Fleet DM composer always visible.** The center pane now carries its
  own message composer (same POST shape as the detail message-form),
  disabled with a hint until a row is selected, retargeted on selection
  via the new `dispatch_id` in the fleet context.
- **Details column: 5 tabs instead of 6 cards.** Identity, Runtime
  Activity, Control, Resources, Recent Session Log as a tab strip
  (vanilla JS, no-JS fallback shows all panels); the standalone
  Message-thread card is gone (the thread already renders in the DM
  pane). All lifecycle/message/control POST endpoints unchanged.
- **Bounded fleet loading retry.** The cold shell polls `/api/fleet`
  JSON up to 8 times before settling on unavailable+Retry instead of
  reload-looping; the hard-reload path has a Retry link.
- **Spec-configurable worktree authority branch.**
  `spec.worktree.authority_branch` (default `develop`, unchanged when
  unset); unknown names fail loud. Lets main-checkout projects
  (e.g. scitex-sdk) provision worktrees without authority refusals.

### Fixed
- **Goal judge follows the verified lane.** When preflight rewrites the
  launch onto a verified provider, `goal_judge` moves with the agent
  (same provider + model, never DeepSeek/Hermes defaults/meta-
  aliases); a judge left on the dead primary paused every goal after 5
  transport failures.
- **Adopt stale suffix worktrees.** Live `sac-<slug>-<suffix>` worktrees
  from the older naming are adopted instead of refusing the start.

## [0.36.0] - 2026-10-24

### Fixed
- **Release gate green: project-picker provider wiring.** Since
  scitex-sdk 0.3.14 the picker tag fail-fasts with no provider URL;
  the test suite now registers the conventional host path in
  `_test_settings.py` (fail loud on missing wiring, never a silent
  empty slot). `scitex-sdk[gui]` is pinned to `==0.3.14` as the
  reproducibility SSoT so CI and dev venvs resolve the same SDK.
- **Release gate green: audit findings cleared.** Absorbed the owned
  PA-306/PS-204 slices (env_save_restore, mirror test names), split
  six multi-assert tests to one-assert (STX-TQ007), untracked
  `.scitex/agent-container/runtime/` from the index + ignore
  (PS-234), and updated two stale asserts to the no-inline-scripts
  contract (`data-fleet-api`, "Create spec" submit).

## [0.35.0] - 2026-10-24

### Added
- **DM composer Enter-to-send + emoji stamp.** Enter submits the DM
  (Shift+Enter newline); emoji button inserts at the cursor. Text-only,
  POST contract unchanged.

## [0.34.0] - 2026-10-24

### Fixed
- **Goal judge stays on the agent lane, never DeepSeek.** A declared
  `goals.judge_engine` no longer rebuilds `goal_judge` as
  `{provider: main}` (the live pool, currently DeepSeek-serving). It is
  validation-only now; the emitted judge is always the agent-lane
  `meta-muse-spark-1.3-contributor` block (xhigh reasoning).
- **Fail-fast owned-worktree check.** The ownership read now runs before
  the prelaunch gauntlet instead of after minutes of credential
  rotation and store work — a branch/record mismatch refuses in under
  a second (measured 0.36s live on a real mismatch).

### Added
- **Heartbeat nonce enrollment + rotation.** The listen server now
  enrolls and rotates the goal-judge challenge (`SAC_NONCE_CHALLENGE_ROTATION=1`
  to arm; dark by default). Verdict side already wired; ledger untouched.
- **Image prune + disk pressure verbs.** `sac image prune [--keep 3]
  [--dry-run] [--yes]` reclaims dated SIFs; `sac image disk [--path]
  [--alert-threshold 85]` reports pressure with an alert pointer.

## [0.33.0] - 2026-10-24

### Added
- **State-ordered roster + pin-to-top.** Online agents first, then
  needs-attention, then idle (alphabetical in-band). Right-click pin
  floats favorites above the bands (localStorage, square PIN chip);
  pinned agents win auto-select.
- **Auto-open first online agent.** The DM thread + Details populate on
  load instead of a dead placeholder (bounded retry for late rows).

### Changed
- **Telegram-style DM.** Thread fills the pane and scrolls; composer
  pinned at the bottom with breathing room on all four sides.
- **Name shown once.** Roster carries the context; DM pane and Details
  fragment no longer repeat the agent name (full detail page keeps it).
- **Equal-height 3-col panes** sharing one viewport-based row height with
  internal scroll; bottom dead band reclaimed (133px to 3px).
- **Unmistakable selection.** Accent bar + tinted fill + bold name + hover.

## [0.29.3]

### Fixed
- **Cross-host fleet rows render as `remote`, not blank.**
  Registry rows declaring a different host (no local config, no local
  runtime observation possible) now carry `status="remote"` with the
  owning host in the liveness evidence, instead of no status at all.

## [0.29.2]

### Fixed
- **Web/CLI delete now closes local shared-store instances rows.**
  Previously only the cross-host path closed the row, so a local delete
  left the fleet listing a ghost that the next delete reported as
  "not found". The existence probe counts an instances-only row, and
  local delete closes active rows with `exit_reason="deleted"`.
- **Fleet table no longer collapses under Bootstrap `td` rules.**
  Agent table styles are scoped so rows render one-per-agent.
- **Verified users can drive agents on the declared container hostname.**
  Own-scope control includes `SCITEX_AGENT_CONTAINER_HOSTNAME`, so web
  actions work from inside the Hub django container.

## [0.32.1] - 2026-10-23

### Fixed
- **Center column labeled DM; Details cards expand hierarchically.**
  Short first, expand on demand (Identity + Message thread open).
- **No inline scripts in leaf templates.** The cold-shell warm poll lives
  in fleet-details.js.

## [0.32.0] - 2026-10-23

### Added
- **Fleet page is a three-column DM workspace.** Narrow agent+LED roster,
  center DM chat thread, right shared Details column (Cards DM idiom,
  leaf-side). Row click loads the chat center + facts right.
- **Buzz filter with Ctrl+K.** Free-substring match across the roster;
  Ctrl/⌘+K focuses, Esc clears; the kbd hint sits inside the box.
- **Right-click row menu.** Inspect / Open / Start / Restart / Stop /
  Forget / Delete / Focus message — no agent-name suffixes.

### Fixed
- **No duplicate title.** The SDK AppHeader row carries the title; the
  pagehead h1 is dropped. Tab titles unified on Agent Container.
- **No inline scripts in leaf templates.** The cold-shell warm poll lives
  in fleet-details.js (`warmColdShell`).
- **Squared UI (2px max).** No rounded objects except textarea/button/badge.

## [0.31.0] - 2026-10-22

### Added
- **Name-miss hints on attach/start/stop/restart.** An unresolvable
  agent name prints Did-you-mean candidates with the exact command per
  candidate, via one shared helper (regexp, bounded, invalid falls back
  to literal, never auto-acts). Attach's inline matcher now uses it.

## [0.30.1] - 2026-10-22

### Fixed
- **Profile `.env` values with whitespace are quoted.** An unquoted
  multi-word pool value (e.g. `SciTeX Scholar`) word-split at apptainer
  `--env-file` evaluation and executed its tail as a command, so the agent
  FATALed before boot on every start. `shlex.quote` now protects values
  that need it; plain values pass through byte-identical.
- **Pool shadowing warning fires only across distinct files.** The same
  pool file listed twice (resolve + explicit overlap) named itself a
  shadowing hazard; the warning now requires two or more distinct files
  with different values.

## [Unreleased]

### Changed
- **New TUI sessions are minted bare — the session name IS the agent name.**
  The `tui-` prefix is dropped for new sessions; pre-cutover `tui-<agent>`
  sessions keep resolving everywhere (start guard, stop, delivery routing,
  liveness probes, auth-status, attach, heartbeat, registry sweep) until
  they are restarted. No migration step: restart an agent and its session
  comes back bare.
- Remove the generic `--force` option from SAC commands. Use `agents restart`
  to replace an agent, including `--fresh` for a new session; restart keeps
  active-turn draining and supports the same behavior locally and remotely.
- Ship the worktree policy checker and defaults in the Python package as
  `sac worktree policy`. Host policy overrides and SAC-owned MCP state live
  under `~/.scitex/agent-container`; no dotfiles executable is required.
- Route start previews and diagnostics through `scitex-logging`, preserve
  exact protocol stdout, and remove raw-print lint exemptions from `src`.
- Keep rendered stdout free of ANSI color codes when redirected, while
  retaining log prefixes and terminal colors. Account refresh also refuses
  the removed force override through its internal expiry gate.
- Advertise lazy public API names through `dir()` and load each API group
  when that group is accessed.

### Added
- **Worktree policy is now decided in-process; no operator-side executable
  required.** The retired `~/.dotfiles/src/.bin/scitex-worktree-policy` CLI is
  ported into SAC as `_lifecycle/_worktree_policy_engine.py` with the manifest
  bundled at `_baseline_assets/worktree_policy/worktree-policy.json` (plus
  generated harness projections). Starts, dry-runs, explain, and
  restore-worktree use the engine by default, so hosts without the dotfiles
  executable no longer fail closed at `check-projections`. An explicit
  `cli_path` still selects an external policy executable, and
  `SAC_WORKTREE_POLICY_PATH` / `SAC_WORKTREE_POLICY_PROJECTION_DIR` override
  the selected manifest and projections without code changes (without
  overrides, the per-host `~/.scitex/agent-container/worktree-policy/` copy
  wins over the bundle when present).
- **Operator secrets pass into the Hermes profile secret scope.** The
  materializer adds an allowlisted operator set (inference keys) from the
  trusted pool at launch, on top of failover-resolved credentials; missing
  slots warn by name and values are never logged.
- **Secret scope is a declared per-agent axis: `full` (default) | `capsule`.**
  Full passes every pool-file-defined name into the profile env for
  development agents; capsule keeps declared inference keys + delivery
  tokens only for insulated environments. Ambient-only names never pass
  in either mode, and same-name-different-value pool files warn by name.

### Fixed
- **Lifecycle spec authority now fails closed instead of warning through
  provenance uncertainty.** Starts refuse non-git/unreachable sources, dirty
  repositories, a main checkout not on `develop`, linked feature worktrees,
  and live sources that are ahead, behind, or diverged. The former
  `--allow-stale-spec`/environment bypass is removed. Intentional detached
  `sac-authority/<source>-<commit>` snapshots remain supported only when their
  origin identity, HEAD, clean tree, and loaded spec blob match exactly.
- **Prompt assembly is explicit, provenance-checked, and harness-neutral.**
  Omitting `startup_prompts` no longer injects a Claude/scitex-todo prompt,
  while an explicit empty list remains a true no-op. Declared
  `to_home_layers` now control the files that are actually materialized, and
  each home backing receives a SHA-256 manifest covering prompt sources,
  projections, skills, commands, and startup turns. Hermes launch requires a
  verified neutral root `AGENTS.md`, embeds those exact bytes through
  `agent.system_prompt`, and fails with a migration hint instead of silently
  translating a legacy `CLAUDE.md` or accepting divergent home projections.
- **Remote image staging includes SAC's console bootstrap package.** The HPC
  bake context now copies `_scitex_agent_container_bootstrap` alongside the
  main package, matching the wheel manifest and preventing the image `%test`
  from installing a `sac` entrypoint whose import target is absent.
- **The base-image Hermes version gate matches its immutable source pin.**
  Hermes commit `b635448768d6ba49bc1f75bd381f32336dde7ac8` declares version
  0.21.2, so the recipe, artifact label, package manifest, and integration
  contract now verify 0.21.2 instead of rejecting the correctly pinned source
  as 0.21.1.
- **HPC CI test scratch stays node-local.** The managed scratch resolver now
  honors an existing writable runner-provisioned child of `/tmp` or `/var/tmp`
  before considering shared storage. Test paths therefore no longer inherit
  GPFS setgid modes or violate jailed-path invariants; per-run naming, cleanup,
  and the GPFS source/image bind remain unchanged. Host-shape checks now test
  the actual private-directory invariant under node-local `/tmp`, and the
  fixed-width statusline normalizes HPC FQDNs to their unique node label.
- **Inline agent spawn cannot mutate a linked authority spec.** The host now
  returns the existing `409 already_exists` contract when an inline
  `agent_spawn(overwrite=true)` targets a per-agent directory or `spec.yaml`
  installed as a symlink. Regular host-owned inline specs retain their explicit
  overwrite behavior; git-backed specs must be changed at their source and
  redeployed with `sac agents link-specs`.
- **Legacy TUI ownership fails closed through the SciTeX status protocol.**
  Existing central instance stores gain the five nullable ownership columns
  through scitex-dev's public declared-field evolution before a TUI launch. Pre-field incarnation rows
  now emit `process/3` with explicit unverified ownership instead of leaking a
  raw `KeyError`, and never authorize a name-based signal.
- **Plain agent restart preserves the harness conversation.** Internal
  process replacement during guarded `agents restart` no longer clears
  `session_id` or `session_id_history` when the resolved session policy is
  `continue`. An explicit `--fresh` restart resets those artifacts.
- **Restarts survive transient credential-proof blips and report loudly.**
  The start leg retries twice (5s, 15s) on a cooldown-gated Hermes proof
  abort instead of stranding the agent DOWN; revoked-key aborts and the
  pre-stop proof still fail loud immediately. Restart errors now also
  reach stderr when stdout is piped (previously only `--json` showed
  them).

### Removed
- **The retired per-agent SQLite contract and its misleading Python namespace.**
  The inert `SCITEX_AGENT_CONTAINER_STATE_DB` injection, rename rule, and
  `sac whoami` field are gone; durable state continues to use
  `scitex_dev.store` and the PostgreSQL endpoint on port 55432. The active
  `_state/state_db*` modules and tests are now named `_state/state_store*`,
  with no compatibility modules under the old import paths. Historical ADRs
  and shipped-version changelog entries retain the old names as records.

### Added
- **Write-capable agent tasks now pass the harness-neutral worktree policy
  gate.** SAC invokes its packaged worktree policy checker before a
  new Claude, Codex, or Hermes harness process starts; automatically resolves a
  stable agent-owned linked worktree while preserving/refusing dirty or
  conflicting checkouts; exposes the migration plan in dry-run/explain; fails
  closed on missing, denied, stale, malformed, or hash-inconsistent results;
  and records `policy_sha256` plus `projection_sha256` on the incarnation.
  Host policy overrides and generated projections live under
  `~/.scitex/agent-container`; no external script or bypass is required.
- **Hermes Cards messages now enter the visible TUI as durable steer turns.**
  Cards 0.52 supplies a responder-issued exchange id and a PostgreSQL
  doorbell; SAC preserves that one id through `202 Accepted`, sender-attributed
  terminal rendering, final native HTTP status, and exact notification ACK.
  Only one turn owns a session, duplicate hints coalesce at the durable poll,
  staged human input is never overwritten, and a long jittered poll covers
  missed doorbells. Hermes compiles the Cards MCP server in tools-only mode so
  its Claude-specific notification poller cannot race this rail. Startup also
  refuses a Cards database it cannot authenticate, while `agents explain`
  reports Cards ingress, Cards tools, and optional CCT as separate facts.
- **An autonomous Hermes TUI wakes through Hermes' own idle heartbeat instead
  of remaining passively `ready` after one turn.** `spec.autonomous.enabled`
  now arms one native `/heartbeat` command at successful launch, using
  `idle_kick_after_s` (60-second Hermes safety floor) and `kick_text`. The
  recurring prompt requires a fresh Cards ownership/overlap check before any
  edit. Hermes fires only while idle with an empty input queue, so no SAC
  busy-loop, token-burning poller, or human-steering race is introduced
  (ADR-0028). The wake contract also parks merely-pending external CI until a
  later heartbeat instead of holding the active turn with serial polling
  sleeps; genuine running tests/builds remain unaffected. Existing live agents
  are not restarted by this change. A stable SHA-256-derived per-agent offset
  (0–59 seconds, bounded by the configured interval) prevents identical fleet
  specs from waking a shared inference engine as a thundering herd; the
  configured interval remains the minimum idle backoff.
- **`/uvwork` is bound from the host scratch volume instead of accumulating in
  the apptainer overlay upper on the root LV** (ADR-0024; operator directive
  2026-09-02 「ディスクは /scratch 使ってくださいね」). Ninety of the 123 agent
  specs point `TMPDIR`, `UV_CACHE_DIR`, `UV_INSTALL_DIR` and the agent venv at
  `/uvwork`; the base image creates that directory and **nothing bound it**, so
  every byte went to `overlays/<agent>/upper/uvwork` on the host's ROOT volume.
  Measured on `scitex-compute-04` 2026-09-03: 11.7 GB (`sac`), 3.3 GB
  (`scitex-dev`), 3.0 GB (`scitex-hub`), 2.5 GB (`scitex-cards`), 1.9 GB
  (`scitex-storage`) — and the root LV filled to 0 **four times** on
  2026-09-02, while `/scratch` on the same host is a separate 3.0 T volume with
  2.8 T free.
  Each start now resolves the host scratch root once and appends
  `--bind <root>/sac/agents/<agent>/uvwork:/uvwork:rw` in the argv finalize
  layer, after every spec-declared bind so a spec that binds `/uvwork` itself
  still wins. The directory (mode 0700, idempotent across restarts) is created
  on the REAL launch path only — `build_run_argv` is also what `sac agents
  explain` and `sac agents start --dry-run` call, and a read-only command must
  neither write to the host nor fail on a launch-time host condition; on a
  host with no scratch root those two show the refusal a start would hit
  instead of raising it. The per-agent directory is derived by ONE function
  (`scratch_uvwork_dir_for`, keyed on the effective `config.name`) that the
  launch bind and `scratch-migrate` both call, so the two cannot disagree —
  they would for every `hosts:` spec, whose effective id carries a
  `-<hostname>` suffix its spec directory name does not.
  No spec changes: `binds:` and `startup_commands` are untouched fleetwide.
- **`scratch_root:` (and `scratch_root_reason:`) in the per-host
  `config.yaml`.** An absolute path, or the literal `none` — the written
  decision that this host keeps `/uvwork` in the overlay, which is **refused
  without a stated reason**, as is a `scratch_root_reason:` with no
  `scratch_root:` beside it. With no declaration the default `/scratch` is
  probed (compute-01 and compute-03 have no `config.yaml` at all, so the
  default has to work without one); with neither a declaration nor a
  `/scratch`, sac **REFUSES to start the agent** naming the missing path, the
  config key, the config file and all three fixes. There is no env-var knob:
  falling back to the overlay silently is the bug this replaces.
- **`sac agents scratch-migrate [--agent NAME]… [--apply] [--json]`** — moves
  each STOPPED agent's `overlays/<agent>/upper/uvwork` to
  `<scratch_root>/sac/agents/<agent>/uvwork`, so the historical copy stops
  occupying the root LV and the next start finds uv and the venv already in
  place. **Dry-run by default**, printing per-agent sizes, per-agent decisions
  and the total it would move. A RUNNING agent is refused by name (its
  container has the overlay mounted) and so is one whose liveness the runtime
  adapter could not determine — "unknown" is not "stopped". Applying copies,
  **verifies** every path, size and symlink target against the source, and only
  then removes the overlay copy; a verification mismatch keeps the source and
  says so. Exit codes: 0 sound, 1 the plan does not describe the sweep, 2
  refused.
  Two refusals come straight out of the first real dry-run, which found both:
  **(a)** run from inside an agent container, the probe called the agent
  executing it "stopped" and offered its 10.3 GiB — `is_running` is a pid file
  plus `os.kill(pid, 0)`, the recorded pid was 3190806 and the container's
  `/proc` topped out at 74275, because the container has its own PID namespace.
  The verb now abstains whenever `APPTAINER_CONTAINER` /
  `SINGULARITY_CONTAINER` is set, naming the vantage and saying to run it on
  the host; sizes still print, since the overlays are read through a bind mount.
  **(b)** `scitex-hub` and `scitex-hub-mobile-ux` declare ONE `--overlay`, as do
  `scitex-cards` / `scitex-todo` and eight `handyman-*` specs, so one 2.6 GiB
  tree was listed as movable twice. Shared sources are now refused on every
  claiming row, each naming the others, with ownership computed over the whole
  roster rather than the `--agent` subset.

### Removed
- **`state_db.DEFAULT_DB_PATH`, and the ~4900-times-per-run test ceremony that
  rebound it.** The engine deletion below left the PATH behind — a `Path`
  naming a `state.db` that nothing created and nothing could open — explicitly
  deferring its removal as "a separate change with a separate argument",
  roughly fifty test modules having saved and restored it as isolation. This
  is that change: the constant is gone, with 102 save/set/restore lines across
  32 test modules, 31 imports they orphaned, one sentinel entry in the test
  suite's state-floor alarm, and two tests that asserted properties of the
  constant itself. Neither could fail any more — the constant selected no
  storage, so a wrong value moved nothing.
  **`$SCITEX_AGENT_CONTAINER_STATE_DB` is NOT removed** and is still
  sandboxed per-test: sac injects it into every container, `agents rename`
  rewrites it inside the spec, and `sac whoami` reports it. It no longer
  selects storage, so a leak can no longer misdirect a write — it is kept
  sandboxed because subprocesses inherit it.
  Several fixtures still `importlib.reload(state_db)` to re-derive a constant
  that no longer exists. Those reloads are inert and their docstrings now say
  so; rewriting them is deliberately left out of an engine deletion.
- **The storage engine itself. sac opens no local database, and the audit rule
  that says so now has no allowlist to read around it.** `state_db.py` kept a
  connection factory, `init_schema`, `open_db`, `table_counts` and the
  `KNOWN_TABLES` whitelist every generic reader walked; all of it is deleted,
  along with `state_db_schema.py`. The shape they had reached is the argument
  for deleting rather than keeping them: `KNOWN_TABLES` was already an EMPTY
  tuple and both schema constants pure SQL comments, so `init_schema` issued
  no DDL, `open_db` handed out a connection to a database with no tables, and
  `table_counts` could only return `{}`. Nothing in `src/` called any of the
  three. What remained created an empty file on disk and answered every
  question with a plausible zero — the exact success-shaped wrong answer each
  departing table was removed to avoid, one level up.
  `state_db.py` is now a namespace: two id helpers and the accessor
  re-exports.
- **The `db_path` chain through `_lifecycle/_instances.py`.** It was added
  2026-07-14 to PIN a per-agent database for the health monitor's restart
  callback, which runs on a background daemon thread — without it, writes
  followed a mutable process-global and landed in another test's database
  under pytest and in the live fleet file on a real host. Both were observed.
  Every write on that path now addresses the store through `SCITEX_STORE_DSN`,
  so the parameter had spent its last weeks being threaded from
  `make_restart_callback` through `restart_and_record` to
  `record_local_instance`, where nothing read it. A pin that pins nothing
  reads as an isolation guarantee that is not being made.
- **The fourteen one-shot `scripts/migrate_*_to_postgres.py` carriers, their
  five shared helpers and their nine tests.** A one-shot migration does not
  earn permanent tooling. No carrier logged its own run, so completion was
  established externally: the source files are gone fleet-wide (a manifest of
  33 `state.db` files was taken 2026-08-29 before deletion), and each
  destination store holds rows stamped BEFORE its cutover — history only a
  migration could have written. `sac_channel_import` keeps 53 import records
  naming source host, path and id window across three hosts.
  **One exception is recorded as a loss, not a completion:**
  `migrate_diary_to_postgres.py` measured 32 heartbeats on compute-04 the
  night of the port and the destination holds 1, on an append-only store where
  every tick is its own record. Those rows were not carried and the source is
  now destroyed. The script is deleted because it has nothing left to carry on
  any host — not because it finished.

### Changed
- **The retired engine's NAME is gone from every tracked file outside
  `docs/adr/`, and a gate keeps it that way.** #1274 removed the engine; this
  removes the vocabulary, which is the half that carried the last reversal —
  a previous removal was undone in effect rather than in commit, because the
  code stayed clean while the documentation went on naming the engine as the
  default. 69 lines across 30 files: module and test docstrings, four copies
  of one container banner, two quoted operator rulings, eleven citations of a
  task-board id, and the notes under `[Unreleased]`. Every line keeps its
  facts, dates and measurements; only the name goes, replaced by what it was
  in that sentence — a driver, a catalogue table, a local file, a retired
  engine.
- **The nine changelog lines under SHIPPED version headings are left alone,
  deliberately.** `[0.26.3]`, `[0.25.0]`, `[0.21.25]`, `[0.21.20]` and the
  never-published `[0.21.16]` each describe what that release actually
  contained. Rewriting one does not remove the dependency — it makes the
  published changelog disagree with the published tag, which is the same
  failure as an incident record losing the cause it names. So sac does not
  reach zero, and that is the correct answer rather than one to engineer
  around: the honest instrument for a frozen record is an exemption, not an
  edit. `[Unreleased]` is still enforced, because nothing has shipped
  claiming it yet.
- **Three of those lines were stale, and two of them were wrong.**
  `_fleet_env.py` quoted scitex-dev's `resolve_target` on a sentence that
  module no longer contains — it now reads "deliberately no third" — so the
  quote is restored to what the cited source actually says.
  `test_state_db_acl_policy.py` said `lineage` was "still" on the old engine;
  it moved to PostgreSQL on 2026-08-28, which the neighbouring test file's own
  docstring already said. `openai_session_store.py` pointed at a frozen
  constant that was deleted along with the allowlists.
- **The footprint ratchet's FILENAME no longer carries the engine's name**, and
  is now `tests/develop/test_retired_engine_footprint_frozen.py`. The scans
  read file CONTENT, so a path was never an offence — but the old name was the
  last thing in the repository forcing a cross-reference to spell the word, and
  two files had to.
- **The task-board card cited for the 159x per-call connect measurement is
  re-identified as `store-connect-cost-per-call-20260828`.** Its previous id
  embedded the engine's name, eleven docstrings cite it as provenance, and an
  identifier is not exempt. Mangling it in those citations would have made them
  unresolvable, so the card was superseded and cross-linked instead: the
  original keeps its history and is closed as re-identified, NOT as completed.

### Added
- **`tests/develop/test_the_engine_name_stays_gone.py` — the name gate.** The
  footprint ratchet next door asserts that nothing USES the retired engine;
  this asserts that nothing NAMES it. The two are deliberately independent:
  prose can name the engine without importing it, and — as the vendor scan
  exists to prove — code can open it without naming it. `docs/adr/` is exempt,
  both detectors are exempt, and a staleness gate deletes an exemption that
  stops matching, so it cannot decay into a blessed filename. Ignore-rule
  PATTERN lines are exempt — a `.gitignore` line excluding the engine's files
  is a refusal, not a mention — while comments inside those same files are
  prose and are not. Verified by planting the word in a tracked source file:
  the gate goes red, and green again once it is removed.

### Changed
- **The footprint ratchet keeps its scans and loses its allowlists.** Four
  frozen inventories (the module, script, test and DDL lists) are empty, and
  their staleness tests were vacuous with them — a test that cannot fail is
  worse than no test, because the file still lists it. The predicate "every
  module importing the retired driver appears in the frozen list" collapses
  to "nothing imports it", which is the rule the operator asked for with no
  list between the reader and it. The import scan, the `CREATE TABLE` scan
  (with `POSTGRES_DDL` for legitimate PostgreSQL definers) and the VENDOR
  scan all stay, as do the planted-file positive controls. The vendor scan is
  the one that must outlive the others: a vendored session object is the
  shape the engine returns in once nobody writes the import, and no import
  check can see it.

### Added
- **`sac agents resume-rate-limited` — the third agent-liveness enforcer, and
  the shape the other two divide the fleet around without covering.** A
  provider rate wall leaves the tmux session ALIVE, so `fleet-reconcile` hands
  off (correctly — there is no corpse), and the banner is not an auth banner,
  so the auth healer's matcher excludes it (also correctly, and it says why:
  *a restart does not fix a rate wall*). Two right answers, and the agent
  stays stopped. On 2026-08-28 a session limit stopped a set of agents at
  ~17:25 UTC, the limit lifted at 19:10 UTC, and nothing resumed until the
  operator asked at 20:56 UTC — 1h46m a human had to catch. The new verb reads
  the reset time out of the provider's OWN banner, HOLDS while the wall stands
  (so it structurally cannot spend a token against a live limit), and then
  CONTINUES the agent through the verified delivery path rather than
  restarting it, because the session and its whole context survived the wall.
  A wall whose reset it cannot parse is held and REPORTED, never guessed at.
  Scheduled as the `sac.resume-rate-limited-agents` JobSpec.

### Removed
- **The retired engine's read surface: `sac db show` / `db query` /
  `db export` /
  `db import`, their MCP and `sac.db.*` twins, and `state_db_health`.** These
  were the last reachable callers of `state_db.open_db` / `init_schema` /
  `table_counts` in `src/`; after this change the three functions have
  definitions and no callers, which is the precondition for deleting them.
  Nothing lost a capability, because none of them could still answer: their
  `--table` choice list is `KNOWN_TABLES`, which is EMPTY, so `db query`
  rejected every value an operator could type and `db show` counted a set with
  no members. `db export` / `db import` were one JSON wire format over those
  same tables — a delta shipped host-to-host — and every table they ever
  carried now lives in the shared PostgreSQL store where each host reads and
  writes the SAME rows, so a round trip could only re-insert a stale copy of
  what the far side already holds. `state_db_health.inspect_store` classified a
  state.db as absent / empty / populated so `db show` could say whether a zero
  meant "no rows" or "wrong database"; its only caller went with `db show`, and
  the design note it existed for is carried in `_maintenance/_roster_state`.
  `sac db clean` / `migrate` / `tick` are unaffected — they maintain the
  `instances` registry, which is on PostgreSQL.
- **`_mcp._tools._db.db_migrate`'s `force` parameter.** It appended `--force`
  to the argv, and `sac db migrate` has never defined that option, so
  `force=True` did not force anything: Click refused the whole invocation.

### Changed
- **`GET /agents` and the `host_exec` ACL denial now name the PostgreSQL
  target they actually consulted.** Both printed `state_db.DEFAULT_DB_PATH` —
  a local-file path neither one opens. The field is there because on
  2026-08-09 an
  empty `agents` list was read as fleet-wide data loss when the honest reading
  was "you asked the wrong database", so dropping it would have restored the
  ambiguity it exists to prevent; it now resolves the real locator instead
  (`host_store` resolves without connecting, so neither path pays for it).

### Fixed
- **`sac agents stop --force` can no longer report success over an orphaned
  TUI container.** Each local launch now records the long-lived PID's kernel
  start time, uid, cgroup, transient scope unit, and systemd InvocationID on
  its central `instances` incarnation. Stop matches every one before asking
  systemd to stop that exact scope, then requires both the launch PID identity
  and every process in the cgroup to disappear. A missing tmux session is no
  longer accepted as terminal evidence; an unverifiable survivor returns a
  nonzero process outcome in scitex-dev's central `status_exchanges` ledger
  and preserves registry/overlay/session state for diagnosis.
- **`agent_send`'s non-blocking dispatch reported `delivered_subscriber_count:
  1` for an agent that had NEVER been started.** Three task cards were routed
  to `scitex-hpc` (`status=defined`, zero tmux sessions) on 2026-08-29; every
  `agent_send` call reported `status="dispatched"` with a hardcoded literal
  `1`, never a measurement — on the cross-host / in-container BROKERED path
  neither loud-failure gate (`pid_alive is False` / `port_reachable is
  False`) can ever fire, because `pid_alive` is always `None` there by design
  and `port_reachable` is `None` for any non-local target. `agent_send` and
  `a2a_send` now attach a `status_code` field (`scitex_dev.status.StatusCode`,
  ADR-0007) alongside the existing string `status`: `http/202 final=False`
  for a genuinely-accepted-but-unverified dispatch (naming the probe to
  confirm it), `scitex/AGENT_UNAVAILABLE final=True` for a registered agent
  demonstrably not running, and `scitex/NOT_RESOLVABLE final=True` for a name
  that does not resolve to a registered agent. `delivered_subscriber_count`
  is now `1` only when a local probe actually confirmed the sidecar is
  listening — `None`, never a fabricated `1`, when reachability could not be
  verified from here. Backward compatible: every existing string `status`
  value is unchanged, `status_code` is additive.
- **`sac.fleet-reconcile`'s liveness was being read from the wrong
  instrument.** Hosts still carry ORPHAN per-leaf `<job>.timer` /
  `<job>.service` units from the retired lowering model, and on
  scitex-compute-04 `fleet-reconcile.timer` reported `active` + `enabled`
  with `SubState=elapsed` and a last trigger of 2026-08-19 — nine days
  silent — WHILE the ecosystem supervisor's `PeriodicRunner` was running the
  same job every five minutes and had logged 3,764 executions of it. Reading
  `systemctl --user list-timers` therefore yields a confidently wrong answer,
  and re-arming an orphan puts a SECOND scheduler on a job that already has
  one. `_jobs/_specs_liveness` now says where these jobs actually run
  (`~/.scitex/dev/runtime/periodic-executions.jsonl`), why the orphans are
  dead, and that they want removing rather than reviving.

### Changed
- **`sac agents rename` now carries an agent's ACL grants, and REFUSES rather
  than guessing when it cannot.** `comms_grants` was the last pair of
  `(table, column)` entries inside `_lifecycle/_rename_db`, and that module
  renamed rows with a single-engine `UPDATE` over a table that has not
  existed since 2026-08-28 — it SKIPS a table absent from that engine's own
  catalogue, so the rename
  reported success having moved nothing. For an ACL table that silence cut
  both ways: the renamed agent silently LOST every cross-group permission an
  operator had granted it (`check_send_acl` asks `has_grant` about the LIVE
  name), while the old name kept a live authorisation nobody owned. The carry
  is now `_state/state_db_grants_rename.rename_comms_grants`, running as its
  own `acl-grants` step in `_rename.apply_plan` with its own inverse on the
  undo stack, and the shared rename fixture seeds a grant so the whole
  rollback matrix — a failure injected at every step in turn — checks that an
  unwound rename hands the permission back.
  - It REFUSES, before writing anything, when a destination identity is
    occupied by a HIDDEN (revoked) grant. `revoke_send` hides rather than
    deletes, so that record is somebody's deliberate decision: taking the
    identity over would silently reinstate a withdrawn grant, and skipping it
    would silently drop the one being carried. Neither is defensible, so the
    step raises and names the blocked pairs. A LIVE occupant is not a refusal
    — it already grants what the carry was for, and keeps its own
    `created_at`.
  - `created_at` travels VERBATIM; the permission was given when it was given.
    That is also what makes renaming BACK possible: the forward pass hides the
    source, so the reverse meets a hidden record at its destination, and a
    blanket refusal would make `sac agents rename` a one-way door for any
    agent holding a grant — the failure `rename_comms_node` names for itself.
    A hidden destination is revived ONLY when its stamp is exactly the one
    being carried onto it, which is evidence the two records are one
    authorisation; a revoked grant carries its own and still blocks.
  - The undo is KEY-SCOPED and must be: "the same verb with the arguments
    swapped" — the correct inverse for the policy and directory stores —
    would also carry over every grant that already named the destination.
- **`comms_grants` was the only ACL-path store still opening a connection per
  call.** The schema and the handle moved to `_state/state_db_grants_store.py`,
  which caches one target-keyed `Store` per process behind
  `run_with_reconnect`, matching the `lineage` / `instances` / `comms_nodes` /
  `channel` stores. `has_grant` runs inside `check_send_acl` on every
  cross-group send and was paying a 10.7 ms `psycopg.connect` each time, and a
  connection dying under the handle had no recovery at all. `_open` keeps its
  name, its module, and its meaning — a FRESH, caller-owned store the caller
  closes — because the migration script and three tests import it by name and
  every one of them calls `close()`.
- **`sac agents rename --json` emits `store_rows` alongside `state_db_rows`.**
  The counts have not come from `state.db` for a while and now cannot: the
  report is the PostgreSQL store's, merged from the instances and grants
  counters under the same `table.column` keys an operator already reads.
  `state_db_rows` is a deprecated alias carrying the identical dict and ships
  for one release — a published output shape is a migration, not a rename —
  and goes in the next minor. The human-readable block is relabelled
  `[store]`.

### Removed
- **`_lifecycle/_rename_db.py`, and with it the last module in `src/` bound
  to the retired ENGINE.** It walked that engine's own catalogue table to
  rewrite an agent's rows across every
  table; every one of those tables now lives in PostgreSQL and is renamed by
  its own step with its own inverse. The `state-db` step, `Layout.state_db`,
  `_rename_db`'s frozen-footprint entry and its test file all go in the same
  commit — a may-only-shrink freeze list naming a file that no longer exists
  is a blessed coordinate waiting for whatever drifts into its place.
- **`_open_instance_pid`'s `db_path` parameter**, which was not merely unused.
  An absent `state.db` made it answer `None` — "not running" — BEFORE asking
  the store that actually holds the records, so on a host with no `state.db` a
  LIVE agent read as stopped and `preflight` let the rename proceed underneath
  it.

## [0.28.2] - 2026-09-22

**Three weeks, one theme: the fleet grows up.** Named engines let one spec
declare several runtimes with one picked at start; the harness/engine split
means any agent can run on Qwen, Codex, or Claude; and the GUI, the images,
and the lifecycle all learned the same lesson — never let one slow or stale
thing take down the whole fleet.

### Added
- One spec declares several named engines (`engines:` + `--engine`), with
  start-time switching and a restart that refuses an unhonourable engine
  BEFORE stopping the agent (#1287).
- `sac agents migrate-engines`: writes HARNESS x ENGINE into every spec, and
  `sac agents list` reports which engine an agent is ACTUALLY running on
  (#1316, #1318).
- Codex arrives as a first-class harness: TUI lifecycle, pane inherits the
  Claude hooks, MCP servers inherit the pane's fleet environment, and an
  explicit subscription-engine picker (#1298, #1300, #1303, #1305).
- GUI: agent activity timeline with safe control surfaces, a scoped
  browser-facing Agents dashboard, and a fleet shell that renders before any
  inventory read so one slow control-plane read cannot lose the whole fleet
  (#1505, #1330, #1512).
- The agent-forking command is named `fork`, not `twin`, and paid models
  route through a neutral egress gateway (#1519, #1347).
- Monitoring: alarm when an agent's log is REPEATING, not working (#1525).
- `sac doctor` reports image-frozen package identity (#1492).

### Changed
- **Requires Python >= 3.11**; the 3.10 support claim is dropped (#1523).
- Images: reproducible builds with staged provenance, Hermes pinned in the
  base image, Cards staged exactly, and `psutil` declared a runtime
  dependency (#1337, #1466).
- Lifecycle spec authority fails closed: starts refuse non-git/unreachable
  sources, dirty repos, diverged live sources, and stale bypasses (#1473).
- New agent state lives on scratch, owned worktrees are provisioned before
  launch, and agent tasks gate on a neutral worktree policy (#1428, #1474).
- A2A: scheduled fleet-wide reachability probe, nonce-bound agentic
  feedback, and a cross-host forwarder that resolves peers from the host
  registry — never a silent HTTP fallback (#1284, #1285, #1410).
- Hermes hardening throughout: engine-scoped session identity, progress-aware
  heartbeats, stale-provider recovery, neutral delegation policy, and prompt
  projection provenance verification (#1422, #1475, #1499, #1518).
- Protocol: asynchronous turn receipts, visible delivery binding, 202
  handling, and bridges that refuse without a ledger ACL (#1385, #1398,
  #1404).

### Fixed
- A malformed heartbeat event no longer makes the whole replay
  unprojectable (#1524).
- MCP fleet inventory is host-authoritative (#1481).
- `sac agents delete` reaps a DANGLING spec link instead of reporting it not
  found, and refuses cross-device spec archives (#1520, #1393).
- Standalone hook/probe output routes through scitex-logging (#1473).
- The store DSN no longer points at a READ-ONLY replica (no agent state was
  written from 08-23 until this fix).

## [0.28.1] - 2026-09-02

### Fixed
- The fleet-env injection test no longer encodes where scitex-dev's default
  lands (0.58.1 moved it). Test-only fix; no runtime change (#1281).

## [0.28.0] - 2026-09-01

**SQLite is out.** Every agent-state table — instances, lineage, dispatches,
channel_events, comms_nodes, comms_grants, diary, relocation trio — now lives
in PostgreSQL, renamed by its own migration step with its own inverse. The
storage engine, the one-shot carriers, the allowlists, and `DEFAULT_DB_PATH`
are deleted, and the retired engine's name reaches zero outside `docs/adr`.

### Added
- Renaming an agent carries its ACL grants; `_rename_db` is deleted (#1273).
- `sac agents roles`: 103 of 115 agents could not say what they are for, so
  now they can (#1230).
- Agents come back on their own after a rate wall lifts, and a Fable-capped
  agent switches to opus instead of going silent (#1259, #1313).
- The inbound_dispatches migration that was never written, plus
  `--accept-post-cutover-replay` with a remedy that can be followed
  (#1267, #1265).

### Fixed
- `create` births agents as `session:resume`, not null or continue (#1232).
- The A2A rail stops fabricating `delivered_subscriber_count` and adopts the
  shared StatusCode (#1264).
- Three follow-ups an audit found in the merged migrations, and a diary
  migration that could never write a row (#1246, #1237).

## [0.27.0] - 2026-08-26

**A job that has nothing to do is not a job that failed.** The theme of this
release is gates and scheduled work telling the truth about their own outcome:
a paused account, an empty snapshot run, a skipped database test and a CI
summary that listed only skips were each reporting success or failure on
grounds that had nothing to do with the thing they measured.

### Added
- `sac accounts pause` / `resume`: an account the operator has deliberately
  STOPPED is no longer treated as a broken one, so the keepalive job stops
  failing on his behalf (#1226).
- The credential pool asks whether an account may still RUN, not merely whether
  its token is fresh (#1217).
- The credential snapshot is declared as a **timer**, because a daemon has no
  cron form (#1219).
- CI provisions its own PostgreSQL instead of borrowing the fleet's, so a test
  run can no longer depend on — or disturb — live fleet state (#1221).

### Fixed
- **A CI summary listing only skips hid the failures it was added beside.**
  `pytest -r` REPLACES the reported set rather than appending to it, so `-rs`
  deleted every `FAILED` line from the summary. Now `-rfEs`, with a guard that
  fails in both directions (#1224).
- **A PostgreSQL gate that skips silently is a gate that passes** (#1220).
- The turn-bridge port gate no longer depends on a live port, closing a TOCTOU
  where the probe's answer expired before the caller used it (#1225).
- A scheduled snapshotter no longer calls "nothing to do" a failure (#1223).
- dev-jobs delegate to the interpreter we probed, not to whatever `PATH` holds
  (#1222).
- **The identity drift guard read the RETIRED env name**, so it skipped 110 of
  148 live specs — the guard was running and measuring almost nothing (#1215).
- The image pins `scitex-dev>=0.56.6` and gates it BY SYMBOL, so a SIF built
  without the oplog retry cannot ship (#1214).

### Documentation
- How a BYO machine joins the overlay, and the four traps that cost a day
  (#1216).

## [0.26.3] - 2026-08-24

**Off the retired engine.** Every remaining piece of runtime state that a
container wrote to a private local file now lives in the per-host PostgreSQL on `:55432`,
where a second agent on the same host can see it. This is the release that
carries the migration the operator directed on 2026-08-24, plus the day's
repairs to the things the migration exposed.

### Changed
- **State moved off the retired engine onto per-host PostgreSQL**: both remaining ACL
  tables (#1161) and the ACL pending-prompt flag (#1158); the inbound dispatch
  ledger (#1169); the agent auth cache (#1203); relocation residency, leases
  and journal (#1207); and the two raw `instances` readers now go through the
  accessor that already existed (#1208).
- `PGUSER=<host_user>__<agent>` is derived at launch, so 116 specs need no
  per-spec line (#1204). The incarnations migration is dry-run by default;
  writing is the opt-in (#1202).
- Images pin `scitex-cards>=0.49.1` and gate it **by symbol**, so an image
  that eats or locks cards cannot ship (#1200).
- `skills` nests under `dev`; the old spelling redirects (#1122).

### Fixed
- **Test isolation.** The health monitor leaked out of 25 lifecycle tests and
  wrote a birth-certificate ERROR into whichever test ran ~90 s later, which
  turned `develop` red at random and blamed whatever PR was open; `agent_restart`
  now forwards `thread_factory` like every other seam, and `isolated_state`
  restores `DEFAULT_STATE_ROOT` (#1211, following #1182). The suite no longer
  writes into the live fleet store (#1155, #1188); the pg fixtures skip where no
  cluster exists instead of failing (#1205); the audit gate probes the binary the
  auditor runs (#1157); a dependency's display form is no longer asserted (#1163).
- **CI.** The verdict rail pointed at a retired superuser, which broke every run
  (#1209); a hung test dumps its own stack instead of dying silently (#1185);
  the ci-ring stops re-fetching a sha it holds and stops polling repos GitHub
  says do not exist (#1171, #1173); the status tool measured the wrong runner
  pool (#1165); CLA calls the org reusable (#1115); an unresolvable caller job
  is reported as such (#1116); HookRule provider arg and the PS-140 import test
  combined so the trunk could go green (#1113); two RST underlines no longer
  trip check-merge-conflict (#1196); the loopback bind race is closed rather
  than narrowed (#1198).
- **Comms and a2a.** The reachability LIST endpoint never resolved its own host
  (#1180); `inbox_reachable` could never say "reachable" in production (#1174);
  addressability is split from locality so a portless row stops routing
  (#1179); a usable port in the same row is no longer discarded (#1177); a
  refusal no longer names a cause it has not established (#1176); a tombstone
  no longer refuses the restart after it (#1175); a probe that could not RUN
  no longer reports the pane alive (#1178); the card-event consumer, never
  invoked in production, now is (#1167); the a2a target that is unknown but
  host-local resolves.
- **Accounts.** keepalive names the peer before the attempt (#1190) and declares
  the laptop optional so 23.1% of its runs stop going red (#1197); the help no
  longer names peers that exist nowhere and keepalive names an outcome (#1183);
  a boot that reports SUCC says which account it chose (#1184).
- **Spec handoff.** rc=127 (command not found) was reported as "could not read
  the spec manifest"; each documented exit now says what it proves (#1210).
- **Secrets.** Event-log previews no longer write unredacted secrets to a
  durable JSONL (#1172); `host exec` no longer lets the remote shell re-split
  the user's argv (#1166).
- The per-agent MCP config write no longer leaves the file empty mid-write
  (#1189); `agents list` read the container's HOME and saw 1 agent of 122
  (#1193), and `--capability` searches purpose and role (#1118); `to_home`'s
  guard covers the current board identity (#1192); worktree-gc keeps a
  worktree an ignored file alone could not (#1168); the removed-field error no
  longer tells the reader to delete a live line (#1164); the completion
  installer no longer writes into a tracked rc file (#1162); an agent with no
  identity line launches with one (#1160); a scheduled command no longer
  depends on the ambient PATH (#1159); dev-jobs forwards the two flags its
  refusal names (#1170).

### Added
- `sac doctor --node` asks whether an agent here would have tools (#1194),
  reports specs that collide across hosts (#1191), and checks for one Telegram
  poller per bot token — the 409 storm had no instrument (#1187).
- Images publish a stable browser path so config can name it (#1195).
- A pinned test for the TUI delivery gap: `send_turn` reports success without
  evidence (#1114).

## [0.26.2] - 2026-08-18

**A promotion, and the promotion IS the repair.** `main` was RED on
`test_audit.py::test_audit_all_clean` (PS-140, PS-226, PS-231) while holding code
that had never changed. The auditor moved, not the repo: commit `27369448` passed
GREEN under scitex-dev 0.50.0 and went red under 0.51.0 and 0.54.0 — same commit,
same workflow, a newer rule corpus. `main` pins only the open floor
`scitex-dev>=0.49.2`, so a nightly cron re-runs the last release against whatever
scitex-dev ships that day. `develop` took the identical red and repaired it in
#1117; this carries that repair across. `main` could not have held a unique defect
in any case — its tree hash equals the merge-base tree, and its one unique commit
is an empty promotion merge.

The control that settles it: under the SAME auditor 0.54.0, on the same runner, on
the same day, `develop`'s tip ran green (17081 passed) while `main` ran red.

### Fixed

- **The audit gate goes green again (#1117).** PS-140 and the PS-231 exemptions
  land together, because landing either alone leaves the gate red and makes the
  other look like the cause.
- **25 false test failures traced to an inherited env var (#1123).** `conftest.py`
  now drops `SAC_SPEC_ENV_KEYS` at module scope. The container exports it, pytest
  inherited it, and the suite reported 2 failed / 19 errors that vanished with the
  variable unset — 47 passed. Deleted rather than set to `""`, because an empty
  manifest is itself meaningful; at module scope rather than in a fixture, because
  the leak travels into subprocesses.
- **`restart --login-expired` stops reprinting the population its own count line
  already reports (#1126).** The per-agent UNOBSERVED/no-session lines duplicated
  the summary on every 5-minute pass.
- **`host exec` no longer swallows the peer's output (#1101).**
- **`priority` routes singleton-reconcile through the peer map (#1102).**
- **SSH quoting is owned by the builder, for both branches (#1103).** An
  `env_preamble` must not change how a command is quoted; the command is a real
  argv list and both branches space-join it.

### Added

- `sac agents send --queue`: a message reaches a Claude Code agent during its
  turn. It waits behind the current turn and is read at the next step. sac
  reports success only when Claude Code took it out of its input box. Without
  the option a busy agent still refuses the message.
- **The account quota cache refreshes on a schedule (#1085).** Placement decisions
  were reading day-old numbers; a stale snapshot now triggers a re-measure rather
  than being trusted.
- **`send` names the verb that actually reaches the agent (#1104).** Only a PROVEN
  route switches the verb — a strategy alone does not.

## [0.26.1] - 2026-08-17

Six commits, and the theme is the same defect in five different places: **a
check that runs, computes the correct answer, and has no consumer.** A broken
check gets contradicted eventually; these were right, and the information died
in the field.

### Fixed

- **A STALE quota snapshot now triggers a re-measure instead of being trusted
  (#1095).** Measured on scitex-hub, compute-03: its quota cache was present,
  well-formed, and 23 HOURS OLD. The boot gate asked only "does a cache exist",
  so the picker read the pinned account's previous-day percentages — 7d=15% —
  as evidence the pin was fine. The account was at 7d=100%, capped for days.
  hub answered "You've hit your weekly limit" on every turn while the restart
  reported success. Refreshing that one cache revived it: the picker then chose
  a 7d=8% account by itself. The selector was never wrong; it was fed a day-old
  number and had no way to know.

  PRESENCE and AGE now answer different questions and stay separate. Presence
  means this host runs a quota system, so the gate is ARMED — always. Age means
  the numbers may no longer be true, so the cache is re-measured before the
  pick. The first attempt at this fix routed staleness into the ABSENT-cache
  path, which DEGRADES when its refresh fails — that would have started booting
  agents on a present-but-blind cache instead of refusing them, re-opening the
  2026-07-20 incident while fixing hub's. Two existing tests caught it.

- **The status line FITS, and shows the 7d quota (#1097, #1098).** Measured by
  rendering a live payload through the production renderer: 131 characters,
  truncated by the pane at ~86, mid `Opus 5 (1M conte…`. Truncation eats from
  the RIGHT, so it discarded ctx, 5h and the account — every NUMBER — while
  keeping the identity, which is the one part a human already knows.

  Two redundancies were paying for it: the agent name appeared twice (once as
  the name, once as the workdir basename, because sac repos are named after
  their agent), and the model carried the payload's prose parenthetical.

  `7d` is the substantive half. hub's incident was a 7d=100% account while 5h
  read LOW; the pane displayed the reassuring number and hid the fatal one, and
  `seven_day.used_percentage` was in the payload the whole time.

  The width budget is 76 and it is MEASURED, not chosen. #1097 shipped 80 on
  the reasoning that 80 is the standard terminal width; measuring the host's
  real tmux panes found TWO populations — 89 columns and 80 — so an 80-char
  line was fine on the pane whose truncation prompted the fix and still
  truncated on seven agents. Host tmux runs `window-size latest`, so a pane can
  shrink to 80 under a running agent; the budget targets the minimum. Do not
  probe the width at runtime: `tput cols` returns 80 from the terminfo DEFAULT
  with no tty, which is right by coincidence at 80 columns and silently wrong
  at 89.

- **`sac host sync --check` no longer reports a finding as ill health (#1093).**
  `--exit-zero` for the timer: a check that finds drift has done its job, and
  an exit code that conflates "I found something" with "I failed" turns the
  unit red for working correctly.

### Changed

- **`accounts list` refreshes the quota snapshot before rendering it (#1094).**
  Operator, asked twice: 「sac accounts list should automatically refresh the
  snapshot beforehand … it is just time consuming for me to type it by
  myself」. A stale snapshot here is worse than none — measured the same day,
  same account, two hosts: one read 7d=15% while the account was capped at
  100%. This is the command an operator reaches for to decide which account to
  use. `--no-refresh-quota` opts out. The refresh is USAGE-ONLY and never
  touches a credential.

- **A failed dispatch now NAMES the `host:` line that chose the peer (#1096).**
  2026-08-09: fleet specs carried `host: ywata-note-win`; the lifecycle verbs
  dispatched there and twelve agents died with `Permission denied (publickey)`
  — a message naming the AGENT and never the field that picked the destination.

  Not a refusal and not a probe. `_host_chain.resolve_host_chain` deliberately
  exempts a bare STRING pin from the reachability oracle: for a LIST the verdict
  CHOOSES among alternatives, but a pin has no alternatives, so probing could
  only REFUSE — and the module's invariant is "never a licence to reject a host
  the operator asked for". The pin is still obeyed and the peer's error
  propagates unchanged; only the silence is removed.

## [0.26.0] - 2026-08-17

Promotes 50 commits of accumulated `develop` work to `main`. Cut because
the fleet had drifted into the state a frozen version number produces:
**five installs all reporting `0.25.0` and running four different builds**
(measured 2026-08-17 — compute-01/02/03 on `g42c71961`, compute-04 on
`ga039898d`, the laptop on `g96820bd1`, an agent container on `ge3600683`).
A version that does not move stops being an answer to "what is running
here", and every propagation check downstream of it inherits the lie.

It also unblocks the release pipeline itself. `sac freshness check` reported
`release-run: last release run (main) ended in 'failure' — NOTHING SHIPPED`,
and the three failures were all on `main` only:
`test__env_snapshot.py::test_snapshot_is_not_written_under_world_writable_tmp`,
plus two in `test__restart_verify_session.py`. All 26 tests in those files
pass on `develop` (measured before cutting this), so `main` was failing on
code `develop` had already fixed — the promotion IS the repair, not a
change that needs one.

### Added

- **`accounts list` states each account once, not once per host.** The
  fleet view rendered the cross product — four accounts times every host
  that answered — so a healthy five-host fleet produced twenty rows
  carrying four accounts' worth of information. Identity and usage belong
  to the Anthropic account and are now stated once (freshest cache wins);
  credential freshness belongs to one file on one machine and is NEVER
  collapsed, so three VALID hosts cannot hide one EXPIRED one — divergence
  renders as `VALID x2; EXPIRED on <host>`. `--by-host` keeps the exploded
  view. (#1087)
- **sac renders its own status line**, naming agent@host, workdir, model,
  context, 5h quota and the active account. The account field exists
  because nothing inside a running agent could answer "which account am I
  actually using" — every check had to be made from outside the container.
  (#1086)
- `agents list` marks the caller's own row with `is_self` (#1074).
- `image list` shows `built_at` and the resolved symlink target (#1073).
- A drift warning when a spec's inert sibling copy is newer (#1083).
- Codex Python SDK as a fourth harness (#1047), `resolve_harness_key` and
  the HarnessDescriptor registry, and `spec.residency resident|one-shot`.
- Fleet-wide `agents list` and `accounts list` with an honest reachability
  header — a partial fleet never renders as a whole one (#1050).
- `start` verifies the launch before reporting it, so a dead agent is never
  reported as SUCCESS.

### Changed

- **BREAKING: apptainer is the only container engine.** `container.runtime`
  is abolished rather than kept as a one-value field — a vocabulary word no
  implementation stands behind is a promise the code will break.
- **claude-hud is gone entirely, including the opt-in that kept it.** The
  status line no longer delegates to any external renderer and
  `statusline.py` imports no subprocess module at all; a test asserts that
  against the production source so a future shell-out cannot creep back in
  however it is spelled. (#1088)

### Fixed

- 26 fixes across the CI verdict ring (owner resolution, poll budgets,
  consecutive-failure caps), auth healing, credential rotation, and the
  account store. Notable: the auth-heal narrator no longer announces it
  "CANNOT report a clean fleet" while reporting one (#1084), and `ci-owner`
  reports the repo name GitHub returns rather than a constructed guess
  (#1081).

## [0.25.0] - 2026-08-16

### Fixed

- **Nothing ever applied the declared JobSpecs to a host; provisioning now
  does, and arming is collective.** sac declares nine periodic jobs and
  registers them with scitex-dev correctly — `discover_jobs()` finds all
  nine — but no code path in this repo had ever called an apply verb.
  Measured before the change: `rg` over the whole tree for any
  `ecosystem up|install` / `dev {timer,cron,service} install` invocation
  returned **24 hits and zero of them executable** — READMEs, the
  CHANGELOG, docstrings and test comments. `sac installation boot`, sac's
  only host-provisioning path, listed seven steps and applied nothing.

  Four states were being conflated, and only the first two were ever true:
  **DECLARED** (a JobSpec in the repo), **REGISTERED** (`discover_jobs()`
  can find it), **APPLIED** (a unit file exists on this host) and **ARMED**
  (`systemctl enable`, the only state that fires). The mechanical cause of
  the gap is that scitex-dev's `do_install` writes the unit files and then
  merely PRINTS `systemctl --user enable --now <unit>` to stderr without
  running it — so one `install` applied all nine timers and arming them
  took nine hand-typed commands. On 2026-08-15 seven of ten sac timers
  were duly found `disabled` on scitex-compute-04, including the sweep
  that restarts agents wedged behind a frozen "Login expired" banner.

  Two changes close the sac-side half. `sac dev timer enable` and
  `sac dev cron enable` are now BULK verbs: given no NAME they arm every
  declared job of that kind, exactly as `install` already did. `disable`
  stays strictly per-name and the asymmetry is deliberate — bulk enable is
  convergence, bulk disable is a fleet outage with one word of typing
  (`sac.accounts-refresh` is the fleet's sole OAuth refresher against a
  single-use token). And `sac installation boot` gained a step that
  applies AND arms every declared job, reporting per-job APPLIED/ARMED
  state and never aborting the bootstrap when a host cannot arm.

  That step is the BASE CASE, stated as such: a convergence timer cannot
  arm itself, so the recursion needs something that runs unconditionally
  on a host with nothing. The periodic half that re-asserts the invariant
  afterwards is deliberately NOT declared here — one job converging every
  registered leaf belongs in scitex-dev's own provider, not as N copies in
  N leaf packages. It is carded there
  (`scitex-dev-collective-apply-and-convergence-for-declared-jobs-20260815`)
  together with a second finding: `ecosystem up` lowers timer JobSpecs to
  crontab lines while `ecosystem dev timer install` writes per-leaf units,
  both surfaces are live, and calling the former on a host carrying the
  latter would double-supervise all nine sac timers.

### Changed

- **`cli_pkg/_dev_jobs.py` split at the line it already had.** The
  grammar tables (`GROUP_KINDS`, `GROUP_VERBS`, `Deprecation`, the verb
  shape sets) move to `cli_pkg/_dev_jobs_grammar.py`; `_dev_jobs.py` keeps
  the Click command builders and re-exports every public name, so
  `_jobs_audit` and the existing tests are untouched. The file was at
  512/512 lines; it is now 371.

### Removed

- **`spec.container.runtime` — the container-ENGINE choice is abolished.**
  Operator, 2026-08-14: 「runtime を選べること自体を廃止、apptainer 一本化」
  「うちはかつ丼だけ出す店です」. What was abolished is the CHOICE, not just
  the alternatives, and what is bought back is containment as a default
  guarantee: by default nothing leaks out, and there is one fewer field a
  reader can be wrong about.

  The field was not a stale option, it was a stale LIE. Measured on
  scitex-compute-04 before the change: **112 of 112 spec files declared it,
  every one of them spelling `none`** — the value meaning "no container
  engine" — while every one of those agents ran inside apptainer. The fleet
  told the same lie on ywata-note-win (106/106) and scitex-compute-03
  (105/107). Nothing read the field. It was
  parsed into `ContainerSpec.runtime` and consulted by no launch path; the
  engine actually dispatched comes from `spec.runtime` (the HARNESS
  launch-mode axis), a different field that merely shares the name.

  Declaring the key is now a hard load error naming the one-line fix, the
  same posture `spec.access` and `apptainer.container_workdir` took when
  they were removed. There is deliberately no accept-and-ignore branch and
  no deprecation window. The check keys on key PRESENCE, not truthiness:
  the check it replaces read `if cr and cr not in VALID_CONTAINER_RUNTIMES`,
  so a `runtime:` written empty or null passed unexamined — the exact shape
  that lets a removed field survive a migration sweep unnoticed.
  `VALID_CONTAINER_RUNTIMES` is gone and was deliberately not replaced by a
  one-member set: a set of one is still a menu.

  **Sequencing note for operators.** Old code REQUIRES the key (explicit-fields
  ruling) and new code REJECTS it, so the two states are mutually exclusive.
  Strip the line from a host's specs immediately AFTER upgrading that host's
  sac, never before.

- **`sac agents send`: the bare-host `claude --resume` fallback is gone** —
  the one path that genuinely ran an agent outside apptainer during normal
  operation. When no A2A port was recorded, the command shelled out to a
  full Claude agent TURN on the host, in the agent's workdir, with the host
  operator's `~/.claude` credentials. It could not have worked anyway: a
  contained agent's session lives in the CONTAINER's `~/.claude/projects/`
  store, so a host-side resume finds nothing or resumes an unrelated host
  session — worse than an error, because it looks like it worked. The
  command now refuses and names the real condition. `--no-stream` and the
  trailing `-- <forward>` escape hatch went with it: both existed only to
  shape a `claude` argv that is no longer built.

### Fixed

- **The MCP `image_build` tool advertised an engine that does not exist, and
  could never have run.** Its signature carried `runtime: str = "docker"` —
  an engine ripped out 2026-05-13, offered as the DEFAULT — and it passed
  `--runtime`, `--target` and `--image` to `sac image build`, which accepts
  none of the three. Every call died on "no such option" before building
  anything, while the documented surface read as a working capability. It
  now mirrors the CLI exactly: positional layer, `--sandbox`, `--dry-run`,
  and no engine parameter at all.

- **The "no container engine" refusals no longer point at ripped-out
  engines.** `ClaudeSessionRuntime` / `OpenAISessionRuntime` told the
  operator they required `spec.runtime: docker | podman` — engines gone
  since 2026-05-13 — sending the reader after a knob that had not existed
  for months instead of at the launch-mode spelling that was actually
  wrong. Both now name apptainer and state that sac never runs an agent
  outside it. Behaviour is unchanged and was already correct: they fail
  CLOSED, returning False rather than falling back to the host.

### Added

- **A test that pins the containment invariant** (`tests/scitex_agent_container/
  config/test__container_engine.py`). The repo had argv-shape assertions
  and a resolver unit test, but nothing that said "and there is no OTHER way
  an agent gets launched". It pins: the adapter set `_get_runtime` may return
  is closed to the two apptainer-dispatching runtimes, for every accepted
  `spec.runtime` spelling; every SDK spelling resolves a real
  `ApptainerContainerRuntime` and never `None`; both session runtimes fail
  CLOSED when no engine resolves; and `sac agents send` refuses instead of
  running the turn on the host.

- **The `#NNN` rule now lives in ONE place, and stops firing on hex colours
  and code.** The rule was correct and the wording was good, but it existed
  only as a shell hook, and it refused six things it should never have
  refused. Measured against the shipped hook before this change:
  `#589abc` BLOCKED, `use #589abc for the border` BLOCKED, `#123456`
  BLOCKED, `` the token `#589` is data `` BLOCKED, a fenced block holding
  `#589` BLOCKED, and `a dash &#8212; here` BLOCKED. A gate that fires on a
  hex colour gets switched off by the first person it inconveniences, and
  then the real rule is gone too.

  The predicate and its refusal text moved into
  `_baseline_assets/telegram_hooks/_telegram_rules.py`, which is now the
  single source of truth, per the operator 2026-08-12: 「mcp も同じですね。
  同じルールなので、ルールは一つの場所に、shell 用の hook と mcp のフィルタで
  同じルールを適用させて ssot に、が良いかと」. Two thin adapters call it —
  `enforce_telegram_no_bare_issue.sh` (Claude Code hook JSON → rc 0/2) and
  `python3 _telegram_rules.py --text-stdin` (raw text → one JSON line), the
  language-agnostic contract the TypeScript MCP server calls. Neither
  composes its own wording: the refusal text IS the fix instruction the
  operator reads on his phone, and two paths that format their own drift.
  That is not a hypothetical — a rule enforced on one path and absent on the
  other is exactly how a bare `scitex-dev #589` reached him on 2026-08-11.

  Two decisions were added to the author's original three, in the same
  documented form so a reader can disagree with the choice rather than guess
  whether it was one. (4) A `#` glued to ASCII letters is a colour, not a
  reference — deliberately ASCII-only rather than `\w`, because Python's
  `\w` matches CJK and would also swallow `#970の話`, a REAL bare reference
  written without a space. (5) Code is data, not prose: a number inside a
  fence or an inline code span is being shown, not cited, and is blanked
  with the same NUL fill as URLs so it still cannot bridge a number to a
  parenthesis outside it.

  `tests/integration/telegram_hooks/test_telegram_rule_ssot.py` drives BOTH
  adapters over one shared table and asserts they return the same verdict
  and the same wording. That they call the same function is an
  implementation detail, and an implementation detail is not the property.

  Two adapters agreeing is necessary but not sufficient: that suite stays
  green whatever they agree ON, including a wrong answer. So the predicate
  is also tested directly, at the mirrored path
  `tests/scitex_agent_container/_baseline_assets/telegram_hooks/test__telegram_rules.py`
  — the decided accept/reject table asserted against the one function that
  decides it, plus the API the adapters consume (the `Verdict` shape, the
  `as_dict` payload the MCP binding serialises, and the `ESCAPE_ENV` name
  both honour). A shared predicate with no direct unit tests is exactly the
  thing that drifts.

- **`sac agents reconcile` refuses a MASS restart: N corpses with no tmux
  server at all is ONE event, not N agents dying.** The reconcile timer is
  currently disabled and has never run; this is what has to land before it is
  safe to arm.

  `_runners/_tmux/_tmux_probe.py` treats tmux's "no server running" as a
  CONFIRMED-empty fleet — it returns `{}`, a real observation, not `None` — and
  `_verdict_tmux._observed_snapshot` rescues that only `if not snapshot and
  in_sif_fn()`, i.e. only inside a container. This job runs under
  `systemd --user` on the HOST, where `in_sif()` is `False`, so `{}` passed
  straight through as "every session is genuinely absent".

  Correct when a tmux server is normally absent. Catastrophically wrong when
  the server dying IS the failure mode — which is what happened on 2026-08-11,
  when the host's tmux server went away and took eleven agents with it inside a
  two-second window. Every one of them reads as an independent corpse whose
  spec asks to be kept running.

  The existing budget does not cover this and is not the thing that fails: it
  throttles per agent (30-min debounce, 2/agent/hour) and per pass (10), and
  neither is fleet-wide. **10 restarts/pass x 12 passes/hour = up to 120
  container starts an hour** on a host that just had a resource event, with 90
  of 113 specs opted in. It does not even fail fast — `tmux new-session` spawns
  a server, so `sac agents start` SUCCEEDS into a host that just lost one.

  A pass that would restart more than one agent while **no tmux server exists**
  now withholds every restart, spends no budget, and exits 2 (new verdict
  `FLEET-BLACKOUT`, grouped with `UNKNOWN`/`BUDGET-UNKNOWN` because the pass
  looked and could not resolve what it saw).

  The predicate is SERVER-ABSENT, not zero-sessions, and that distinction is
  the design. Both incidents show an empty session list and demand opposite
  responses: a live server holding no sessions means the AGENTS died — the
  2026-06 OAuth rotation killed 33 with tmux untouched, and recovering exactly
  that is why this job exists — while no server at all means one thing killed
  them together. An earlier draft keyed on zero sessions and would have blocked
  the first; `test_whole_dead_fleet_is_recovered` caught it on the first run.
  The fact separating them was already in the probe's hands (`rc != 0` plus a
  no-server marker versus `rc == 0` with no rows) and was being discarded at
  the boundary; `list_sessions_activity_detailed` now carries it, and
  `list_sessions_activity` keeps its exact contract.

  A single corpse is still restarted even with the server gone — refusing there
  would strand a one-agent host, and one restart is a blast radius the
  per-agent budget already bounds.

- **The fleet-reconcile job description no longer promises a give-up it does
  not implement.** It claimed an unrecoverable agent is "RECORDED as degraded
  instead of bounced endlessly". The recording is implemented; the giving-up is
  not. The hourly cap is a ROLLING window, so steady state for an agent that
  can never recover is 2 restarts/hour forever (~48 container starts/day) —
  which `_budget.py` argues deliberately, since a permanent give-up would
  strand an agent that crashed three times last March. The behaviour is right
  and the sentence was wrong; it now says "bounded RATE, not eventual
  give-up". A promise nobody keeps is worse than no promise.
### Changed

- **`exit_reason='crashed'` is now `'pid_absent_at_sweep'` — the value names
  the check that ran, not a fate it never established.** The GC sweep does not
  witness anything die. It runs `os.kill(pid, 0)` at an arbitrary later moment
  and writes a row for every pid that is no longer there, which supports
  exactly one claim: *this pid was not present when we looked.* It wrote that
  as `crashed`, and paired it with `ended_at=now()`, which reads as a time of
  death nothing measured.

  Both were believed. Measured 2026-08-12: eleven agents on the fleet host
  carried `ended_at=2026-08-11T17:54:26Z, exit_reason='crashed'`, and **three
  separate readers** took the identical second across eleven rows as proof of
  a simultaneous kill — then reasoned about what could kill eleven processes
  at once. Nothing did. They had died **10h46m earlier**, across a two-second
  window when the host's tmux server went away, and `17:54:26Z` was
  `now_iso()` evaluated *once* before the loop and stamped on every row the
  sweep reaped. An identical timestamp across N rows is the expected output of
  one sweep; it is not evidence about the agents.

  Saying *at sweep* in the value is the load-bearing half: it warns that the
  `ended_at` beside it is the moment we looked, not the moment it ended.

  Backward compatible in both directions. `crashed` is still accepted on read
  — live databases hold those rows, they mean exactly what the new name says,
  and dropping the old spelling would send every existing corpse down
  `_reconcile/_rule.py`'s "an exit_reason this rule does not know" path, which
  refuses to act, silently making real corpses unrecoverable. `db clean --json`
  emits **both** keys carrying the same count, so a consumer reading `crashed`
  does not start seeing a zero — which would be precisely the "success value
  that is also the didn't-check value" this change exists to stop producing.

  The general rule, which outlives this field: **a field whose name asserts
  more than its check performed will be believed at its name.** Nobody audits
  the query behind a value that already sounds like an answer.

### Added

- **An agent that declares the Telegram MCP and resolves no bot-token slot no
  longer comes up silently mute** (`runtimes/_cct_rail_verdict`,
  `runtimes/_cct_rail_alarm`, `sac agents cct-audit`; card
  `sac-cct-rail-loud-when-no-slot-resolves-20260812`). When no
  `CCT_BOT_TOKEN_<SLOT>` resolves, `prune_tokenless_telegrammer_mcp` removes
  the MCP server — correct, by operator ruling — but it removes the rail in
  BOTH directions at the one moment nothing can report it: the agent starts
  perfectly, reports healthy, and cannot even self-diagnose, because `health`
  is a tool on the server that just went away. The 2026-08-12 outage was found
  by the operator noticing silence.

  Nothing checked that the two halves of the mapping agree. Candidates are
  derived from the AGENT NAME; the pool is named by whoever wrote it. The new
  `sac agents cct-audit` swept compute-04 and measured **81 specs declaring the
  channel, 15 resolving a token, 66 not** — and its "did you mean" column (pool
  slots sharing a word with the agent, reported to a human and NEVER acted on)
  named four live mismatches, two of which nobody had reported: `neurovista` →
  `PAPER_NEUROVISTA`, `neurovista-paper-writer` → `PAPER_NEUROVISTA_WRITER` (a
  WORD-ORDER difference no derivation rule can bridge), `scitex-clew` →
  `PAPER_SCITEX_CLEW`, `spartan-dev` → `DEV`.

  The verdict is THREE-VALUED. `_secret_pool.read_pool` now reports whether a
  MISS is conclusive: a read that sourced no secret FILE holds only the
  launching process env, which can prove a slot present but never absent. That
  flag is the 2026-08-12 root cause in one bit — the pool was on the host and
  `sac-listen.service` had no `SAC_SECRETS_ENVRC`, so three consecutive
  diagnoses said "there is no token on 04" when the truth was "it was not in
  the LAUNCHING PROCESS". A pool that reads clean but holds no
  `CCT_BOT_TOKEN_*` at all is likewise UNKNOWN, not 80 confident false alarms.

  It does **not** gate the start: 66 of the 81 inherit the channel request from
  the spec templates as scaffolding, Telegram is a comms rail rather than a
  boot dependency, and a stranded agent is more silent, not less. Instead every
  alarming verdict is RECORDED in sac's event log (subsystem `cct-rail`,
  three-valued at the source) and a `blocker` is PUSHED at the lead (ADR-0013)
  — over the LEAD's Telegram, not the broken agent's, so a mute agent shouts
  with somebody else's voice. The push is gated on evidence somebody meant this
  agent to have a bot (a declared slot, a near miss, or a rail that used to
  work here), because paging all 66 would rebuild the ignored alert channel the
  2026-08-10 prune was written to remove. `cct-audit` lists all of them
  regardless and exits 1, so a timer or a relocation preflight can gate on it.

  Token values are never read, logged, or transmitted anywhere in this path —
  presence only, slot NAMES and pool source PATHS at most.

- **A zero on the inbox now names its cause: `deaf_inbox` vs `not_running`.**
  `inbox_subscribers: 0` has always been confounded — it means a detached
  inbox adapter *or* an agent that is not running at all — and
  `_listen/_reachability.py` has warned about that in its own docstring since
  it was written. Every consumer since has had to *remember* the warning, on
  the surface an agent consults right before handing over work, and the record
  says they do not: 2026-07-14, three agents read a wall of zeros as a deaf
  fleet and escalated a P0 that did not exist (every agent in their lists was
  simply stopped); 2026-08-12, a peer read the same zeros as evidence that
  "reach decays with uptime".

  Measured on the fleet host that morning: **15 registry rows, 9 reporting
  `unreachable`, and all 9 had no tmux session, no `sac mcp channel` process,
  and an `instances` row stamped `ended_at=2026-08-11T17:54:26Z`,
  `exit_reason=crashed`.** Not one of them was deaf. They were dead, and their
  registry rows had outlived them — still advertising a pid, a port and a
  `turn_url`, with no field anywhere saying otherwise.

  So the zero is now paired with the one instrument that is independent of the
  broker's own bookkeeping — the host's tmux table — and the result is NAMED on
  every `GET /agents` row, on `GET /agents/<name>/status`, and in
  `sac agents health`:

  - `fault: "deaf_inbox"` — a live session observed AND 0 subscribers. The
    state that was previously unnameable, and the one worth alarming on: green
    at every surface, work routed to it, work evaporates.
  - `fault: "not_running"` — the row outlived the process. Not a delivery
    fault at all; there is nothing to deliver *to*.
  - `fault: null` — healthy, or a reading nobody could take.

  Only a POSITIVE observation convicts: a snapshot we could not take (a wedged
  tmux, or the container-blindness trap where an empty result is a namespace
  boundary rather than an empty fleet) yields no fault, and an agent whose spec
  does not declare the `tui` runtime is never convicted on a missing tmux
  session it was never going to have. The overlay is a REPORT and is wired to
  nothing destructive — least of all `deaf_inbox`, whose subject is by
  definition a healthy session a restart would destroy.

- **The Stop hook now REPORTS the queue that was waiting on a human, because
  that queue had stopped existing** (`_never_stop_when_task_remains/
  _awaiting_operator.py`). A card with `status=blocked` sends no nudge —
  deliberately, so blocked work stops nagging — and is also excluded from the
  runnable-items count this hook prints. Those two facts together mean nothing
  surfaces it and nothing counts it, so an agent reporting "board clear" is
  telling the truth about the only number it can see.

  Measured 2026-08-11 on two boards, discovered independently by two agents
  within minutes: `scitex-agent-container` 38 blocked / 21 `operator-decision`;
  `scitex-dev` 69 blocked / 24 `operator-decision`, oldest 2026-07-19. Three
  weeks of questions naming the operator as the gate, unasked — and the
  operator had asked one of those agents that same night whether it had
  anything for him and got one item back.

  The general shape, which outlives this fix: **a queue excluded from the
  alarm is a queue nobody is waiting on.**

  It REPORTS, it does not gate. A card blocked on the operator is correctly
  waiting and must not stop an agent from stopping; a gate would make this
  hook unstoppable, and the first thing anyone does with an unstoppable hook
  is bypass it. The line therefore rides on `systemMessage`, the one field a
  Stop hook can emit while still ALLOWING the stop — which is also the only
  channel that reaches the "board clear" agent, since there is no block
  `reason` on that path. The block `reason` is left byte-identical: it is
  scitex-cards' text, and it feeds the loop-guard signature, where an age in
  days would be exactly the every-turn-moving value that stops the guard ever
  tripping.

  The AGE is the part that does the work: `⏸ 21 card(s) awaiting the operator
  (oldest 47 days) — surface or reclassify`. A count alone reads as steady
  state.

  `blocker=agent-wait` is deliberately excluded — an agent waiting on another
  agent is a different failure with a different owner, and counting it here
  would misattribute the gate and dilute the number.

  **The report NAMES THE STORE IT READ**, redacted, with the store UUID:

      ⏸ 21 card(s) awaiting the operator (oldest 47 days) — surface or reclassify
         read from postgresql://scitex_cards@127.0.0.1:55432/scitex_cards (uuid 1d55dd6e)

  This fleet currently has four stores — two Postgres clones, an abandoned
  retired-engine inbox sidecar (365 rows, 149 unseen, zero-byte WAL, no write since the
  previous morning while readers kept attaching), and a YAML file that
  `scitex-cards done` resolved to while `$SCITEX_CARDS_DB` named Postgres. A
  count with no named source is unfalsifiable: it looks identical whether it
  came from the live board or from a corpse. The identity comes from
  `scitex-cards resolve-store` — the target the package actually opened — not
  from `$SCITEX_CARDS_DB`, which is only a claim, and the gap between those two
  is exactly how a reader ends up quoting an abandoned store. The UUID is
  carried because a URL alone cannot separate two clones of the same database.
  Any password in the target is redacted before it is printed or cached.

  The store probe runs only when there IS something to report, so a clean board
  still costs one subprocess; both are inside the same TTL cache. A zero is the
  one answer that prints nothing, so the cache file records `count` and `store`
  even then — the audit trail the line cannot carry.

  **The query states its scope instead of inheriting it**, because building
  this turned up the same defect inside the fix. `list-tasks` silently ANDs
  `$SCITEX_TODO_SCOPE` into its filter, and measured on the live board:
  baseline 21 rows, with `SCITEX_TODO_SCOPE` set 0 rows, with an explicit
  `--scope ''` 21 rows again. An alarm that an ambient environment variable can
  quietly turn to zero is WORSE than no alarm — it converts "nobody looked"
  into "we checked and it was clear". The tests therefore run the ambient-scope
  case explicitly, against a reader that reproduces the measured behaviour,
  with a control proving that reader really is silenced without the fix; a
  suite that only ever ran with the variable unset would have gone green and
  shipped it.

  Cheap and silent by construction, because this runs on every stop attempt: a
  hard subprocess timeout, a 15-minute TTL cache under the runtime tree, and a
  NEGATIVE cache so a database that is down is paid once per TTL rather than
  once per stop. Every failure — missing reader, refused read, timeout,
  unwritable cache — returns the empty string and prints nothing, so the hook
  degrades to exactly its previous behaviour. (The live board really was
  refusing reads intermittently while this was written: `ExportRefused:
  notifications row ... has no record_json payload`, minutes before the same
  query answered with 21 rows.)

- **`sac image build --reproducible` — the build verb can finally express
  "build reproducibly", and sac finally calls the round trip it has had access
  to all along.** scitex-container has shipped the whole apparatus for months
  (`build_reproducible`, `capture_lock`, `generate_locked_def`,
  `compare_locks`, the `.verified` / `.unverified` markers, the use-time gate),
  all publicly exported. sac referenced none of it — an `rg` over `src/` found
  **zero** hits — and no `.lock` / `.verified` / `.unverified` had ever been
  written on the fleet host. The round trip had never run.

  It could not run. `build_reproducible()` took no build CONTEXT, and sac's
  entire contribution to a build is a staged one: a copy of its own source
  tree beside the `.def` plus a symlink to the prerequisite layer's SIF,
  because the shipped recipes pull sac in by relative path
  (`%files scitex-agent-container-src`, `From: ./sac-base.sif`) so the SIF
  pins the source that shipped the recipe. Those paths exist only inside the
  staging dir; resolved against the containers dir they do not exist, and
  apptainer FATALs before running a line of `%post`. (Same mechanism as the
  long-standing observation that rebuilding a SIF by hand goes wrong while
  building through the `sac` verb works — a raw `apptainer build` on a shipped
  recipe fails for exactly this reason. Always use the verb.)

  scitex-container 0.4.0 adds that `cwd`; this release calls it. The new verb
  captures the version set that actually landed into a `.lock`, emits a
  version-pinned `.def`, rebuilds from it through the same staged context,
  compares the two version sets, and marks `.verified` or `.unverified`
  carrying the drift. A mismatch is a **finding, not a build failure** — the
  image stays usable with its provenance honestly recorded as unproven.
  `--skip-verify` captures the lock and pinned recipe without the second
  build, and says plainly that the result is unmarked.

  "Reproducible" here means **environment identity** (the same version set
  comes back), the reading the operator chose. Byte-for-byte identical digests
  are explicitly out of scope.

- **`proxy` is buildable.** `_LAYERS` mapped only `base` and `scitex`, so the
  shipped `apptainer-proxy.def` was a recipe nothing could build — even though
  `build_layer_from_source` documents `base`/`scitex`/`proxy` and
  `resolve_bootstrap_sif` already names `proxy` among the top-of-stack layers.
  An oversight, not a policy.

### Fixed

- **`a2a_send` no longer tells a sender to wait for a reconnect that has no
  process to happen in.** A 0-subscriber send raised `no_subscriber_error`,
  whose remedy says — correctly, for a live agent with a detached adapter —
  "NOT LOST … do NOT re-send … it replays on their next connect". For a
  *stopped* agent that advice is inverted: no session exists to reconnect, so
  the row sits in `channel_events` until someone deliberately starts the agent,
  and the sender waits forever behind reassuring text. This is the same shape
  as the `sac-04` incident (a name that was never registered, queued all day
  behind the same "it's queued" advice) one layer over — and on 2026-08-12 it
  applied to 9 of the 15 registered agents on the host.

  The send path now reads the `fault` the listen route publishes and raises a
  distinct `target_not_running` failure with the opposite remedy. It still does
  **not** tell the caller to start the target: whether a stopped agent should be
  running is an operator decision, not a side effect of someone wanting to
  message it.

- **`sac agents health` no longer asserts a process state it never observed.**
  The unreachable branch ended with "The process is up; its inbox adapter is
  not attached" — a claim about the process the command had not made and could
  not make. It was wrong for 9 of 15 agents on the host. It now reports which
  zero it is, and when the cause is unconfirmed it says so instead of guessing.

### Changed

- **The base inputs are pinned.** `ubuntu:24.04` is a moving tag — Canonical
  republishes it for every point release — so `apptainer-base.def` and
  `apptainer-proxy.def` now bootstrap from the digest of 24.04.4 LTS, the
  exact base the live fleet image was built from. `yq` and `cargo-binstall`
  move off `releases/latest/download` to v4.53.3 / v1.21.1, and rustup gains
  `--default-toolchain 1.97.1`. Every one of those values is what the live
  image *already carries* (verified in-image), so the pins freeze the current
  state rather than moving it. `gdu` was already pinned for the same reason.

  `@anthropic-ai/claude-code@latest` is deliberately **left floating**: the
  recipe documents that float as an explicit operator directive (carry the
  latest of all ecosystem packages; unlock the `fable[1m]` model). The
  consequence, stated plainly: a `--reproducible` base build will report
  `.unverified` whenever claude-code publishes between the two builds. That is
  the round trip working — the drift was always there, it was just invisible.

  Note the digest pins the STARTING layer only; `%post` still runs `apt-get
  update`, so apt packages can move. That residual drift is now *detected*
  (dpkg versions are in the `.lock` and compared) but not yet prevented.

- **Every job sac owns is renamed to the ecosystem canonical form
  `scitex-agent-container-<name>`, and the migration that makes that safe
  ships with it** (`sac dev migrate-job-names`, `_jobs/_migrate/`). The rename
  is not cosmetic: scitex-dev derives the unit FILENAME from `JobSpec.name`
  verbatim, so `sac.worktree-gc` and `scitex-agent-container-worktree-gc` are
  two unrelated units with independent enablement, state and triggers. Install
  before uninstall therefore leaves TWO supervisors running the same command —
  the shape that already put a crontab line and a systemd unit on `sac listen`
  against different venvs, dormant only because a `pgrep` guard happened to
  match. A rename is exactly what wakes that up.

  So the migration is ordered by construction — stop → disable → carry
  drop-ins → displace → daemon-reload → install → logging → verify — with
  `install` unable to precede `displace` because each step's action indexes
  into `ACTION_ORDER` and a test asserts the ranks are non-decreasing for every
  job. Nothing is deleted (displaced units go to `.old/<timestamp>/`), a unit's
  `<unit>.d/` drop-ins are CARRIED across the rename rather than orphaned under
  a name the new unit never reads, and `sac-listen.service` is in `NEVER_TOUCH`
  with the guard running on every plan the planner returns.

  Verification counts BOTH names: "the new unit exists" is not the claim, "ONLY
  the new unit exists" is, and a surviving old unit fails however healthy the
  new one looks.

  **`sac.accounts-refresh` deliberately keeps its legacy name.** It is the
  fleet's sole OAuth refresher against a single-use refresh token (two racing
  refreshers revoke each other; zero stalls the fleet within hours — measured
  2026-07-09/10) and the only sac timer actually enabled and active. A spec
  renamed AHEAD of its unit would make `sac dev timer status accounts-refresh`
  report the refresher as ABSENT while it refreshes, so the declared name
  tracks the DEPLOYED unit until an operator-supervised cutover renames both
  together. `_names` recognises both prefixes for exactly that window;
  `--include-held` requires `--only`, so a bulk run cannot sweep it up.

### Added

- **A run-selection knob** (`_jobs/_migrate/_selection.py`): `SAC_JOBS_ENABLED`
  or `~/.scitex/agent-container/jobs-enabled.txt` selects which declared jobs
  run on THIS host. `JobSpec` has no host axis, so every discovered job was a
  candidate everywhere while constraints like "`restart-login-expired-agents`
  and `heal-agent-auth` are mutually exclusive" lived only in docstring prose.
  UNSTATED is a third state distinct from "nothing selected": arriving
  machinery must not disarm a host that never opted in, and a host that
  deliberately selected nothing must not be armed. The knob gates ARMING, never
  installing — an inert unit file stays inspectable with `systemctl cat`.

- **Predictable logging for sac's jobs**, as a `10-logging.conf` drop-in on
  scitex-dev's own path convention
  (`~/.scitex/agent-container/runtime/logs/<kind>-<name>.log`). sac's jobs are
  not dispatched through `ecosystem cron exec`, so upstream's log sink never
  installed for them and their output went to the journal under a unit name
  that changed with every rename. A drop-in rather than a unit edit because
  scitex-dev REGENERATES the unit on every install; `append:` rather than
  `file:` so a restart does not truncate the history. A test calls the real
  upstream resolver, so an upstream convention change fails sac's build instead
  of silently splitting the log tree in two.

- **A host-capability refusal on the migration verb.** `sac dev` had none —
  contrary to a widely-repeated assumption, there is no `systemctl` probe
  anywhere in `_dev_jobs.py` or `_dev_jobs_backend.py`, and `manual_hint` will
  still print a `systemctl` line on a QNAP. nas-01 (armv7l) and nas-02 have no
  `systemctl` and mba uses launchd, so `service`/`timer` are unimplementable on
  three of nine hosts; the migration now exits 3 there rather than running its
  whole plan, failing every step, and reporting "NO supervisor" for a host that
  was never going to have one.

- `docs/adr/0022-listen-is-not-a-jobspec.md` — the "`sac listen` must never be
  federated" argument, moved out of a function docstring into the ADR tree
  where this project keeps architectural rationale.

- **`sac dev` job groups are now named after the `JobSpec` KIND, not the
  delivery mechanism** — `sac dev {service,timer,cron} <verb>`, the
  ecosystem-wide grammar every SciTeX package adopts (operator decision,
  2026-08-11). This is not a rename for tidiness. The old groups (`cron`,
  `systemd`) were named on one axis while the filter used another, and
  `_load_sac_jobs` was called with the GROUP NAME — so `sac dev systemd list`
  asked for `kind="systemd"`, which `JobSpec.validate()` rejects at
  construction, and every timer sac owns was invisible to its own CLI for
  weeks behind "No sac systemd-kind jobs." and exit 0. With the group name and
  the kind collapsed into one axis, that bug has no way to be expressed, and
  `_jobs_audit` machine-checks the identity (`Form.GROUP_IS_NOT_ITS_KIND`)
  plus the case where a kind is reachable only through a deprecated alias
  (`Form.ALIAS_ONLY_KIND`).

  The verb set differs per kind on purpose — a verb that makes no sense for a
  kind does not exist for it rather than existing and erroring. `service` gets
  the full lifecycle (`status`/`start`/`stop`/`restart`/`enable`/`disable`);
  `timer` gets `status`/`enable`/`disable` (`enable --now` is the timer idiom,
  so `start` would be a second spelling of it); `cron` gets `enable`/`disable`
  (a crontab line has no runtime object to query).

  `install` / `uninstall` now take an optional job NAME, and every named verb
  accepts the SHORT local name the operator types (`accounts-refresh`) as well
  as the canonical id (`sac.accounts-refresh`). An unknown name exits 5 and
  lists the real ones instead of silently doing nothing.

- **`sac dev systemd` is deprecated with a DATE, not "for the time being".**
  It keeps working and keeps exactly its historical three verbs, so nothing
  new gets built on it, and it carries machine-readable `since=2026-08` /
  `remove_after=2026-10` / replacement metadata that a test enforces: the
  build goes red once the window closes, which is what stops a temporary alias
  from becoming permanent API. The notice is printed to **stderr** — a
  courtesy message on stdout is indistinguishable from data, and that is
  exactly how a stale-registry `WARN:` on stdout corrupted `sac host list
  --json` and turned 7 tests red across three unrelated PRs.

### Added

- `cli_pkg/_dev_jobs_backend.py` — the explicit, testable delegation seam
  between `sac dev <kind> <verb>` and scitex-dev. It probes the INSTALLED
  scitex-dev's real Click tree rather than consulting a hard-coded table, and
  resolves to a PATH rather than a name, so it survives the ecosystem moving
  its job groups. Measured on scitex-dev 0.43.1: the groups already live at
  `ecosystem dev {cron,systemd}`, while `ecosystem cron` / `ecosystem systemd`
  are deprecated forwarding `Command` shims whose own help says "Removed in
  v0.50" — they still run, but targeting them breaks on the next upgrade, and
  because a shim is not a `Group` it enumerates as zero verbs while working
  perfectly. Candidate paths are tried `dev <kind>` → `<kind>` → `dev <legacy>`
  → `<legacy>`, so `ecosystem dev service` / `dev timer` (scitex-dev #566) are
  picked up the moment they ship, with no sac release. An all-empty read is
  the third state ("cannot tell"), never "unsupported" — including the live
  case where `ecosystem dev` exists but its per-kind children do not. A verb
  no surface serves exits 4 naming every path probed and printing the exact
  `systemctl --user …` command to run by hand. `--dry-run` / `--yes` are
  forwarded verbatim, because scitex-dev's gate on mutating verbs is what
  stops `timer disable sac.accounts-refresh` from stopping the fleet's sole
  OAuth refresher. sac deliberately does NOT call `systemctl` itself — the
  argument is in the module docstring.

- `_jobs/_names.py` — the local-vs-canonical job-name grammar, with the
  canonical prefix as a single named constant. That constant is the seam for
  the ecosystem-wide rename to `scitex-<pkg>-<name>`, which is deliberately
  NOT in this change: renaming derives different unit filenames, so it must
  ship with the migration that enforces stop → remove → install.

### Fixed

- **`host:` documented a fallback chain that nothing implemented.**
  `HostsSpec.host` has said "list: priority order; first available host wins
  (fallback chain)" since v3 shipped. Every site that reduced the list took
  `host[0]` and never asked whether that host was usable, so a chain degraded
  exactly as well as a string: not at all. Measured across all six reduction
  sites — `_lifecycle/_verdict_remote.py`, `cli_pkg/lifecycle/_common.py`,
  `_start_single.py`, `_host_routing.py`, `_dispatch.py` and `_attach.py` —
  not one contained a liveness or reachability check.

  On 2026-08-09 specs reverted to a single pinned host, sac ssh-dispatched
  every lifecycle verb to it, the hop answered `Permission denied (publickey)`,
  and twelve agents went down. The documented mechanism for degrading instead
  was sitting inert in the type.

  `cli_pkg/lifecycle/_host_chain.py` is now the ONE place a `spec.host` chain
  is reduced, and all six sites route through it — including `_attach.py`,
  whose docstring already promised it agreed with `start` about where an agent
  lives and would otherwise have opened a session on a different machine than
  the one the agent was launched on. A list is walked in
  priority order and the first candidate not positively REJECTED wins: a local
  entry wins immediately (we are that machine — an ssh hop to self is never
  rendered), a remote entry wins if the reachability probe does not say no, and
  a chain in which every candidate was rejected raises rather than silently
  starting locally on the wrong machine. The refusal names every candidate and
  its own reason, because "down" and "mistyped" have different fixes.

  **A plain string `host: <name>` is NEVER probed and behaves byte-identically
  to before.** It has nothing to fall back to, so a probe could only convert a
  working dispatch into a refusal — a pure regression. Pinned by test, oracle
  and all.

  Reachability is three-valued (`reachable` / `unreachable` / `unknown`) and
  the third value is never folded into either pole, which is this codebase's
  most-shipped bug class. Only EVIDENCE rejects a host: a probe that answered
  no, or a name that routes nowhere. "I could not check" — no oracle supplied,
  a probe that could not run, an oracle that raised — rejects nothing and
  leaves the operator's priority order standing, which is also what makes the
  no-oracle call sites (listings, preflights) byte-identical to the old
  `host[0]`.

  The probe is an injected `(host) -> verdict` callable, matching the
  `peers` / `local_names` seam `classify_dispatch_host` already uses, so the
  resolver stays pure and no test touches the network. The production oracle is
  one bounded ssh round-trip rendered by `build_ssh_argv` — the same primitive
  the dispatch itself uses, so the probe cannot answer about a different route
  than the one taken — memoized per verb, and only ever built for a LIST.

  Two further consequences of asking the whole chain instead of its head:
  `_resolve_singleton_skip` now checks liveness on EVERY bound host (asking
  only the head reported "not live", released the pin, and started a SECOND
  copy beside one already running down-chain), and the `--resume` preflight no
  longer calls a placement remote when the chain names this machine.

- **Two `--json` tests asserted on the wrong stream.** They parsed click's
  `Result.output`, which merges stdout AND stderr, so they passed only while
  nothing else wrote to stderr and went red the moment an unrelated
  third-party jobs provider failed to load and `scitex_dev.jobs` warned about
  it — correctly, on stderr. Real `sac dev … --json` stdout was clean
  throughout. Every JSON assertion now reads `Result.stdout`, and one test
  proves the contract end-to-end in a real subprocess where the two streams
  are genuinely separate files.

## [0.24.25] - 2026-08-05

### Fixed

- **A host name that is DESIGNED to point elsewhere later is no longer usable
  as an identity.** `nas` is not a typo for `nas-03`: the operator's numbering
  scheme deliberately re-points it as hardware is replaced (`nas-01` →
  `nas-02` → `nas-03` → …), so it resolves correctly every single time and
  will one day address a different machine with nothing anywhere reporting a
  problem. sac's own `config.yaml` keyed a peer on it, and so did the script
  that pushes the production OAuth credential to that machine every four hours.

  `_state/moving_alias.py` is now the single registry of such names.
  `Config.validate()` refuses one as a peer key or as a `host.aliases` VALUE
  (the canonical name stamped on every `state.db` row), which also closes the
  `sac host add/set` write path since it already reverts on validation failure.
  `PeersMap` lookup turns the post-migration `KeyError('nas')` into a message
  naming `nas-03`, so every sac dispatch path is covered rather than ssh alone.

  `load()` deliberately still ACCEPTS a config that says `nas` — refusing at
  import time would take every sac verb on every host down in order to fix a
  name. Pinned by a test.

- **`sac agents restart-login-expired` could never exit 0.** `exit_code()`
  returned 2 whenever any report was UNOBSERVED, and the roster is spec FILES
  while the fleet registers far more agents than it runs, by design. Measured
  on the host: UNOBSERVED=92, all 92 reason `no-session`, none wedged, exit 2 —
  for every possible fleet state, healthy or not. A gate that cannot pass is as
  dead as one that cannot fail.

  `PassOutcome.indeterminate()` now separates the reasons. `no-session` is a
  DETERMINATE reading of something this pass already delegates in prose ("a
  missing session is fleet-reconcile's half of the fleet, not ours") — a pass
  cannot both delegate a case and let it decide its exit code. `pane-unreadable`
  and `roster-unreadable` remain genuine indeterminacies and still join
  `BUDGET_UNKNOWN` at 2. `counts()` still reports every UNOBSERVED, so a reader
  sees "unobserved: 92" beside exit 0.

### Changed

- **The container defs pin `scitex-cards>=0.32.0`, BARE.** scitex-cards moved
  psycopg, django and fastmcp into core, so there is no extras subset left to
  pick wrong — which is what took the fleet's board down twice. Verified against
  published PyPI metadata rather than the release notes: `psycopg[binary]>=3.1`,
  `django>=4.2` and `fastmcp>=2.0` are all `CORE=True` at 0.32.0.

  **The floor is 0.32.0 and not lower on purpose.** psycopg became core in
  0.31.8, not 0.31.6 — a peer stated 0.31.6 and measuring says otherwise, and a
  bare pin at that floor would resolve a version with NO DRIVER and succeed.
  Same failure, arrived at from the fix.

  The def contract tests now assert the capability by EITHER route: a
  qualifying extra, or a floor at-or-above the release where the dep became
  core. This file's assertions have now been wrong three times in one day —
  `"scitex-cards[mcp]" in block` (freezes the extras list to exactly `[mcp]`),
  `"postgres" in extras` (calls `[all]` a regression), and
  `extras & {"mcp","all"}` (correct for extras, blind to the pin going bare).
  Each encoded a spelling, so each went red exactly when someone fixed
  something. The predicate now has its own rejection cases — `[mcp]>=0.19.0`,
  bare `>=0.31.6`, bare `>=0.31.7`, bare unpinned — so "provides psycopg" is
  demonstrably able to say no.

## [0.24.22] - 2026-08-02

### Changed

- **The container defs install `scitex-cards[all]`**, per scitex-dev's ADR-0005
  (extras are `all` or bare only; `dev`/`docs` move to PEP 735 groups).
  scitex-cards had already rewritten 25 partial-extra install instructions
  across 17 files after root-causing that a hand-picked partial set (`[mcp]`,
  silently missing `postgres`) took the fleet's card board down. The
  `[mcp,postgres]` shipped in 0.24.21 was itself a hand-picked partial set —
  correct that day, and the same shape as the defect. All three sites
  (`apptainer-base.def:484`, `apptainer-scitex.def:297` uv branch, `:368` pip
  fallback).

  The def contract tests now assert the CAPABILITY rather than the spelling —
  `extras & {"mcp","all"}` and `extras & {"postgres","all"}`. This file had the
  same bug twice in one day: first `"scitex-cards[mcp]" in block`, which reads
  as "carries the mcp extra" and actually freezes the extras list to exactly
  `[mcp]`; then its replacement `"postgres" in extras`, which then called
  `[all]` a regression. Both encoded the current spelling instead of the
  required property, so each went red precisely when someone fixed something.

### Fixed

- **The restart path logged correct operation at WARNING.** The auth pre-flight
  branch is guarded by `if usable:` — the credential is fine and the restart is
  proceeding — and the commonest reason is `skipped-token-fresh`, the DESIGNED
  behaviour (probing would consume the single-use `refresh_token` and rotate
  the shared token for every other agent on that account). sac printed five
  alarming lines above EVERY restart, including "PROCEEDING (fail-open; this is
  NOT a token rejection)", to report success. Demoted to one INFO line; a real
  auth failure is the `RestartPreflightAbort` beside it, which raises
  (`_lifecycle/_restart_preflight.py`).

- **`skill 'X' not found under --add-dir roots []`** named the wrong subject.
  `roots` is empty for every `injection_mode` except `at-import`, so the lookup
  could not have succeeded for ANY name — it reported the skill as missing when
  nothing had been searched. Now a debug line naming the actual condition; the
  warning stays for the case it was written for (roots exist, skill genuinely
  absent) — `runtimes/claude_md.py`.

## [0.24.21] - 2026-08-02

### Fixed

- **A non-empty per-agent `to_home/.claude/CLAUDE.md` silently DELETED the
  shared safety baseline.** The two-pass overlay deploys the shared baseline
  first and the per-agent layer second; `_deploy_marker_protected` REPLACED
  the generated section, preserving only content before the Start marker and
  after the End marker. In the file a container actually loads the Start
  marker is line 1, so nothing precedes it: the per-agent body became the
  WHOLE file and the baseline — prompt-injection rules, hook doctrine,
  task-board obligations — was gone, while the spec looked clean and the
  "startup prompt is long" warning disappeared. Armed but untriggered: every
  per-agent `CLAUDE.md` in the fleet is 0 bytes and an empty source
  early-returns, so the overwrite never had content to perform. Layers now
  COMPOSE within one generated section — the run's first layer replaces it
  (so nothing grows across restarts), later layers in the same run append
  (`runtimes/_to_home_deployers.py`, `runtimes/_to_home_text.py`,
  `runtimes/_to_home.py`). `_deploy_mcp_merge` already refused full-overwrite
  in that same file for the identical "would silently drop the defaults"
  reason. Found by the dotfiles agent.

- **`sac agents list` reported an 11-37 day old login RECORD as the Account.**
  The column read `<runtime>/home/.claude.json`, which Claude Code does not
  rewrite when the credential bind changes; when that file carried no
  `oauthAccount` key the caller fell back to the SPEC label, which for a pool
  agent collapses to the host's shared OAuth identity so every such row read
  alike. Measured on the day it cost an hour: the fleet had ALREADY been moved
  onto one account and the column still showed three, and the one row that
  looked correct matched by coincidence. Adds a third signal and puts it
  first — the live bind, read from each running container's own `mountinfo`
  (`cli_pkg/_helpers/_agent_list_bound_account.py`). Precedence is now
  bind → runtime record → spec label; a remote or stopped agent resolves to
  `None` and degrades to the older signals rather than to a wrong one.

- **Agent containers had no PostgreSQL driver, so every card write failed** with
  "canonical store postgresql://… does not exist" — naming the database, which
  was fine and reachable. The pin was `scitex-cards[mcp]` at all three install
  sites, with no `postgres` extra, so `psycopg[binary]` was never requested;
  the leftover bare `psycopg/` directory (no `__init__.py`, no dist-info)
  imports as a NAMESPACE PACKAGE, so `import psycopg` succeeds and
  `psycopg.connect` does not exist. Raised to
  `scitex-cards[mcp,postgres]>=0.31.6` at all three sites, closing the schema
  drift in the same edit (`>=0.19.0` was satisfied by the 0.25.0 and 0.31.3
  measured in live containers, against a store already on schema v9). Adds a
  build-time gate asserting `psycopg.connect` EXISTS rather than that psycopg
  imports — an import-only check would have passed on the broken image.
  Reported by the scitex-cards agent.

### Changed

- `_blind_cache_remedy` extracted from `_creds/_pick_healthy.py` (518 lines
  against the 512 cap; now 429) and `build_agent_row` + the movement trio
  extracted from `cli_pkg/_helpers/_agent_list.py` (507 → 485). Both originals
  re-export the moved names, so existing import paths and the test seams that
  rebind them keep resolving.

## [0.24.20] - 2026-07-29

### Changed

- **`sac accounts list` grew an Average block and lost two lines the operator
  reads past.** Their monitor re-renders this view every 10s, so what it does
  NOT show matters as much as what it does: the per-account rolling-window
  legend and the fleet-capacity line are gone, and a trailing
  `- Average (n=N)` / `7d (…) [bar] (NN%)` pair now summarises the fleet's 7d
  capacity in one reading. The Average hint participates in the shared
  `hint_width`, so its bar stays column-aligned with the per-account bars
  instead of forming a second ragged edge (`cli_pkg/_account_usage_bars.py`,
  `cli_pkg/_account_list_cmd.py`). `needs_rolling_legend` /
  `rolling_legend_line` stay in `_account_list_render.py` — exported and
  separately tested, so dropping the *echo* is not dropping the *renderer*.

### Fixed

- **A `--yes`-less start refusal was recorded as a permanent STARTUP_FAILED**
  (21 markers on the live fleet, at least 3 confirmed declines). The
  brokered listen's only discriminator on the `sac agents start` subprocess
  is its exit code, and a refusal exits 1 exactly like a real launch
  failure — `write_marker` could not tell them apart. Fix, four pieces:
  (1) the refusal branch (`cli_pkg/lifecycle/_start_single.py`) now emits a
  shared sentinel (`_lifecycle._start_decline.DECLINE_SENTINEL`) that
  `write_marker` matches and refuses to act on — not an exit-code test,
  since a stale host `sac` binary is known to return rc=2 for an unrelated
  reason; (2) `retract_marker` renames `STARTUP_FAILED` to
  `STARTUP_FAILED.retracted` — never deletes, since the marker is the only
  copy of its `stderr_tail`; (3) the ONE retraction call site is the
  already-running no-op in `agent_start`, reached only on a positively
  ALIVE liveness verdict — never on a bare `runtime.start()` returning
  `True` (a background `Popen` or an existing tmux session name is not
  evidence the agent came up); (4) `GET /agents/<name>/status` additionally
  relabels a marker `startup_failed_superseded` when `heartbeat.json`'s
  MTIME (PROCESS ALIVE) — never the `ts` payload field, which routinely
  lags MTIME by tens of thousands of seconds for an idle agent — postdates
  `failed_at` by at least one staleness window. Existing markers are
  untouched by this change; each is superseded/retracted only the next
  time its own agent is observed alive.

### Added

- **Detector: agent overlays that silently mask a base-baked package**
  (incident 2026-07-22). Historical per-agent `pip install`s left stale
  `scitex_cards` copies (0.16.0–0.17.4) in overlay UPPER layers
  (`~/.scitex/agent-container/containers/overlays/<agent>/upper/opt/venv-sac/
  …/site-packages/`); the upper wins over the base SIF, so restarts onto a
  rebuilt base were silent no-ops and the all-clear had to be retracted. New
  `_maintenance._overlay_masking` (+ `_overlay_masking_model`) implements the
  sweep-validated rule: a `*.dist-info` in the upper for a package the base
  provides = MASKED; a bare package dir with only `__pycache__` (zero
  top-level `*.py`, no dist-info) is a benign overlayfs copy-up, NOT masking
  (counting those once caused a false fleet scare). Three-valued throughout —
  missing/unreadable overlay or unreadable base package set reports UNKNOWN,
  never clean. Surfaced per-agent in `sac agents check-health` (human +
  `--json` `overlay_masking` key, flowing through the MCP `agent_health`
  tool) as an observation NEXT TO `healthy`, never folded into the exit code;
  fleet-wide via `sweep_agent_overlays()`. The base package set is read
  lazily (only when the upper actually carries a dist-info) via an
  UNFILTERED live `pip list` of the SIF venv, falling back to the baked
  scitex-\* manifest honestly labelled PARTIAL. The operational rule ships as
  one string (`OPERATIONAL_RULE`, quoted verbatim by the RED rendering and
  `docs/isolation.md` §7): NEVER pip-install a base-baked package into a
  running agent's overlay — hotfix by force-reinstalling the EXACT base
  version or recreating the overlay. `status_cmds.health`'s inbox rendering
  moved to `_health_liveness.print_inbox` (512-line per-file cap).

### Changed

- **CLI output: honest levels, one line per condition** (operator ruling
  2026-07-22 — 「フィードバックがクソ長い、ユーザ目線に立って短く、読みやすく」).
  User-facing start/account paths now route through `scitex-logging` so INFO
  (dim, skippable) / WARN / ERRO / SUCC carry meaning instead of arriving as
  undifferentiated prose:
  - `NoHealthyAccountError` is an EXPECTED refusal, so `sac agents start` no
    longer lets it escape as a traceback (a stack trace reads "sac crashed,
    file a bug", which is false) nor prints the same paragraph twice. It
    carries a new one-line `brief` — e.g. `ERRO: dotfiles: quota unknown for
    user-example-com — run \`sac accounts refresh-quota-cache\`` — and the
    full per-account diagnosis drops to DEBUG. `--json` gains a
    `no-healthy-account` status.
  - `sac accounts refresh-quota-cache` reports through `logger.success`
    instead of bare `click.echo`, and the summary drops the absolute cache
    path (implementation detail). The per-account 5h/7d/ttl figures stay —
    they are what the operator reads to pick an account.
  - `sac agents start` on an already-running agent no longer prints "No-op"
    and then a contradicting `SUCC: <name> started`. The no-op branch reports
    INFO + the three commands that WOULD act; the SUCC line is suppressed and
    `--json` reports `already_running`. **Exit code stays 0** (PR #756's
    idempotent-start decision, matching `systemctl`/`docker start`). Every
    hinted command was executed before shipping: `restart` requires `-y`,
    `stop` does NOT (its `-y` gate covers only the fleet-wide selection
    flags).
  - The ~8 lines of credential-ranking detail (`policy=`, ranking inputs,
    per-account usage) move from the default path to DEBUG; a one-line
    headline naming the agent and picked account stays at INFO. The
    `log_stream` capture seam is preserved unchanged, so the dry-probe
    rotation-notice suppression still works.
- auto-merge-to-develop: trimmed the prose comments added in 0.24.12 to minimal one-liners (operator style ruling — meaning in names, comments minimal); behaviour unchanged.

### Removed

- **Dead runtime dispatch that advertised docker / podman / ssh-remote.**
  `_runners/_tmux/claude_code.py` carried four dispatch blocks (`start`,
  `stop`, `is_running`, `logs`) importing `.docker` / `.podman` /
  `.apptainer` — modules that do not exist in that package — plus
  `_should_dispatch_remote`, which read `config.remote.is_remote` after
  `RemoteSpec` was deleted in WI-6. Neither half could execute
  (ImportError / AttributeError). The live start path is unaffected:
  `_lifecycle/_start.py` → `_runtime_select._get_runtime` branches on the
  top-level `spec.runtime` launch-mode selector into `TuiSessionRuntime` /
  `ClaudeSessionRuntime` → `runtimes/_apptainer_*`, and never reads
  `spec.container.runtime`.
- `spec.container.runtime` no longer accepts `docker` / `podman`. The
  accepted set is now `none | apptainer` (`VALID_CONTAINER_RUNTIMES`),
  matching the 2026-05-13 docker/podman ripout that left `apptainer` as the
  only implemented engine. A spec naming a ripped-out engine now fails
  yaml-validate with a message listing only the engines that exist, instead
  of validating cleanly and dying at dispatch. New
  `tests/scitex_agent_container/config/test__validation_container_runtime.py`
  probes the LIVE resolver (`_container_runtime_for`) for every advertised
  value, so re-adding an unimplemented engine to the enum fails the suite.

## [0.24.11] - 2026-07-22

### Changed

- **BREAKING — every spec field explicit, red-start (operator ruling
  2026-07-21).** `config.load_config` / `load_v3` / `validate_raw` now REQUIRE
  every author-facing field of an agent `spec.yaml` to be WRITTEN — an omitted
  field is a load-time ERROR. 86 required keys for `kind: Agent` (78 for
  `kind: AgentProxy`), derived from the section dataclasses
  (`config/_explicit_fields.py`) with alias tables where YAML keys differ
  (`watchdog.responses.*`, `restart.backoff.*`, `python-venv`). There is NO
  migration phase, NO warn mode, and NO bypass flag — the only entry point is
  `_explicit_validation.validate(doc, path)`; every under-specified spec in
  the fleet goes boot-red at its next start, as ruled. The hint contract:
  ONE error listing ALL missing fields at once (YAML path + expected type +
  current default), followed by a marker-delimited paste-ready YAML block
  whose values reproduce exactly what omission used to mean (loader
  derivations paste `null`: `workdir`, `claude.session`), ending with the
  loaded file's path. The hint provably clears the condition (round-trip
  tested). The 2026-06-23 nine-field "no hidden defaults" subset was
  superseded and removed. Excluded from the required set (each documented in
  the module): `host`/`hosts` (exactly-one enforced by placement validation),
  top-level `session` (alias of `claude.session`), banned/relocated keys
  (`access`, `scheduling`, `container_workdir`, ...), the dead `screen` /
  `startup` keys, and the four keys `load_v3` reads but `validate_raw`
  rejects (`multiplexer`, `env-file`, `exclude_hooks`, `exclude_skills` —
  flagged for operator review). `sac agents create` templates and
  `examples/agents/*` now render the full explicit field set.

### Fixed

- **auto-merge-to-develop: bot-merged commits landed on develop with ZERO CI —
  the sweep now dispatches the post-merge gates itself.** GitHub suppresses
  workflow triggers for pushes made with the default `github.token`
  (recursive-run protection), and the sweep merges with exactly that token, so
  every commit it landed arrived on develop with no check runs at all
  (measured: bot-merged develop head `ae09a078` → check-runs `total_count: 0`;
  its user-pushed neighbours `33c61392`/`8c537754` → 9 check runs each, with
  runners online and idle — not a capacity problem). The sweep's own
  develop-health gate then read that absence as "no red signal to honour" and
  kept merging: green-by-absence. The repo already documents the identical
  hazard for tag pushes in `autobump-release-sweep.yaml` and works around it
  by dispatching explicitly — `workflow_dispatch` is exempt from the
  suppression — but the merge path never got the same treatment. Now, after a
  successful merge, the sweep fires the five develop gates (`POST_MERGE_GATES`:
  pytest matrix, quality audit, lint, import smoke, hosted-runner guard) via
  `gh workflow run … --ref develop` — ONCE per tick, never per merged PR;
  skipped on dry-run; `permissions.actions: write` added for the dispatch. A
  failed dispatch is `::error::`-loud and turns the run red ON PURPOSE (the
  run record stays, per the file's heartbeat doctrine). No PAT/bot token
  introduced. Pinned by `tests/develop/test_auto_merge_dispatch.py`
  (file-only, cannot flake) and mutation-proven: pre-fix workflow → 11/17
  fail; dispatch line neutered → 3 fail; `--ref main` → ref test fails;
  restored → 17 pass.

- **An unreadable OpenAI store deleted the Claude account view.** `sac accounts
  list` called `read_codex_accounts_metadata()` unguarded, on the line *above*
  both the `--json` branch and the Claude credential block. That function raises
  `CodexAccountSyncError` — a bare `RuntimeError`, so click prints a traceback and
  exits 1 — for every degraded state of the OpenAI store once its root directory
  exists, and `sac accounts sync-openai` creates that root permanently on first
  use. An OpenAI-side problem therefore took down the operator's primary
  credential instrument: no table, no TTLs, no usage bars, and a non-zero exit for
  anything parsing `--json`.

  The states that trigger it are ordinary, not exotic: a ChatGPT logout (rewrites
  `auth.json` to `{}`), a store root left holding no `*/auth.json`, a truncated
  write, a file owned by another uid, or an api-key-mode `auth.json` — a
  legitimate auth mode that carries no decodable JWT claims. One broken member of
  an otherwise healthy pool raises for the whole pool. And the command is reached
  most often *during* a credential incident, which is exactly when the store is
  most likely to be in one of those states.

  The Claude reads on that same path were always exception-tolerant; the provider
  axis had quietly lowered the contract. It now degrades to a **third state**
  rather than to absence: an absent store stays `[]` with `openai_error: null`,
  while an unreadable one is `[]` plus the message, surfaced as an `openai_error`
  key in `--json` and an `OpenAI accounts UNREADABLE:` line in human output.
  Collapsing the two would have traded a loud failure for a quiet wrong answer —
  telling the operator their store is empty when it is broken.

  Mutation-proven rather than merely green: with the guard removed, 6 of the 10
  new tests fail; the 4 that still pass are the healthy-store and absent-store
  controls, which must not depend on it.

- **MCP reconnect respawn preserves spec env — store vars survived only the
  first spawn** (P1, card `sac-env-injection-lost-on-mcp-reconnect-20260721`).
  sac delivered `spec.env` (+ the fleet-default layer) to MCP servers ONLY via
  process inheritance (`apptainer --env` → container env → the `claude`
  client → first stdio spawn). A mid-session MCP reconnect RESPAWN goes
  through the bundled stdio transport's sanitized env
  (`{...getDefaultEnvironment(), ...entry.env}`, allowlist
  `HOME/LOGNAME/PATH/SHELL/TERM/USER` — read out of the deployed claude
  2.1.216 binary), so every injected var not declared in the entry's `env`
  block vanished mid-session: scitex-cards' resolve-store flipped stores and
  `store_identity` mismatches appeared while plain-shell children still saw
  the vars. On old scitex-cards vintages this env loss is one of the two
  preconditions for the packaged-example board-wipe class (the shared-store
  var `SCITEX_TODO_TASKS_YAML_SHARED` is deliberately never baked host-side,
  so it lived ONLY in the volatile channel). Fix makes the spec env DURABLE
  where the respawner reads it: the launch argv now carries a
  `SAC_SPEC_ENV_KEYS` manifest naming the injected keys
  (`runtimes/_apptainer_listen_env.listen_env_flags`), and the in-container
  SDK options builder (`runtimes/_sdk_common.build_sdk_options`) bakes those
  keys' literal values into every stdio server entry's `env` block
  (entry-declared keys win) — per-agent-correct because it expands from the
  agent's OWN container env, never the launching host shell (the 2026-07-02
  wrong-identity incident stays fixed). The workdir `.mcp.json` writer
  (`runtimes/mcp_config.setup_mcp_config`) bakes `spec.env` the same way.
  Fail-loud: a manifested key absent at bake time raises
  `SpecEnvUnresolvedError`; a value still shaped like `${VAR}` raises
  `UnexpandedEnvValueError` (never stored as data). New module
  `runtimes/_mcp_spec_env`; PR #319's provider tool whitelist extracted
  verbatim to `runtimes/_sdk_provider_tools` (line-cap split, no behavior
  change).

- **autobump-release-sweep: an ABSENT tag read as a garbage sha — first
  scheduled tick raised a false TAG COLLISION for v0.24.4, which does not
  exist.** `gh api` on a 404 prints the error JSON to STDOUT, so `tag_sha`
  captured a JSON blob instead of "": BUMP fired where TAG_ONLY belonged and
  the collision guard tripped on a phantom tag (run 29804531483, fail-loud
  alarm — report-only held, no mutation). `tag_sha` now accepts only a
  40-hex sha at both the ref and peel reads; anything else is treated as
  absent. Verified live: v0.24.4 (absent) → empty; v0.24.2 (annotated) →
  peeled develop commit.

- **`notify` extra is now closed under `all` (PS-221), unblocking the whole PR
  queue.** `scitex-notification>=0.2.9` sat in the public `notify` extra but not
  in `all`, so `pip install scitex-agent-container[all]` silently under-installed
  the login-relay's email surface. The omission was deliberate and documented —
  `all` could not reference a version that did not exist on PyPI yet — but 0.2.9
  has since been published, so the constraint has expired and the comment
  asserting it was outdated. This single error failed
  `tests/develop/test_audit.py::test_audit_all_clean` on EVERY open pull
  request, not just the one that introduced it, because the audit grades the
  whole checkout rather than the diff.

- **autobump-release-sweep: two state-read defects caught by the first live
  dry-run (2026-07-21), fixed before arming.** (1) `tag_sha` returned an
  ANNOTATED tag's tag-object sha, not the peeled commit — head==tagged-commit
  read as "moved past" and STEADY was unreachable for operator-cut annotated
  tags. Now peels via `/git/tags/<sha>`. (2) `gate_develop` counted every
  completed check-run, so a flaky-then-rerun-green check (two rows for one
  name) kept develop RED forever. Now projects latest-run-per-name
  (`group_by(.name) | max_by(.started_at)`) before classifying, matching
  branch-protection semantics. Both verified against the live commit that
  produced the false readings (bad=0, gate=green; peel=develop head).

### Documentation

- **Account-selection + 7d spend policy are now discoverable** (operator
  2026-07-21: 「burn というポリシーがあるのを初めて聞いた」). New §4 in
  `26_credentials-rotation.md`: `claude.account` pin vs unpinned picker,
  the explicit-`account: ""` spec convention, and
  `SAC_CREDS_7D_POLICY: spread | burn` — spread's headroom-ranking vs
  burn's use-it-or-lose-it ordering, and WHY burn stays gated on the
  fleet reconciler. Host spec templates got the same values as inline
  comments plus an explicit `account: ""` field.

## [0.24.2] - 2026-07-21

### Added

- **Merge->release automation: `autobump-release-sweep.yaml`.** A state-driven
  scheduled sweep (mirroring `auto-merge-to-develop.yaml`'s proven shape) that
  auto-bumps the patch version and cuts a release on every merge-to-develop —
  the automation of the manual `bump pyproject + promote CHANGELOG -> PR ->
  merge -> tag -> push tag` ritual. It advances the version every release so
  uv's `(name, version)` wheel-cache key changes (no stale-wheel reuse — the
  root-cause fix, not the by-symbol workaround). Loop-safety is STRUCTURAL
  (repository state, not event guards): an untagged version is re-tagged, never
  re-incremented. It gates on develop's post-merge all-green check state, fires
  the EXISTING release pipeline via `workflow_dispatch` (no bot token / PAT —
  github.token is used throughout; a github.token tag push does not fire
  `on: push`, so the release is dispatched explicitly), and runs every tick as a
  continuous ghost-tag monitor (tag present but PyPI not serving => off-rail
  Telegram alarm + re-dispatch). Bump/CHANGELOG logic is the tested, dependency-
  free `.github/ci/autobump.py` (unit-tested in `tests/develop/test_autobump.py`).
  SHIPS DISARMED: every mutation is gated behind the repo Actions Variable
  `AUTOBUMP_ENABLED == 'true'`, and the file only executes once on `main` — so
  merging it changes nothing until the operator deliberately arms it.

### Changed

- **Start / start-failure log output is now readable, not a run-on wall**
  (operator 2026-07-19: "めっちゃ汚い"). Format-only — no control-flow, trigger,
  or suppression behaviour changed:
  - The **start-failure diagnostic** (`raise_start_failure` /
    `_start_failure_diag`) now renders as a headline plus clearly separated,
    indented sections (`tmux session`, `inner stderr`, `pane tail`) with each
    section body indented under its label, instead of one flush-left blob.
  - The per-start **`[sac:creds]` credentials-pool selection notice** is now a
    headline naming the agent + picked account, followed by indented fields
    (`file`, `policy=…`, `picked usage`) and a one-entry-per-line ranking-inputs
    list, instead of a single run-on sentence. It still writes through the
    caller's `log_stream` (the `preflight_from_config_path` dry-probe
    suppression seam is preserved — it is NOT routed to a logger).
  - Hook failures in `_hook_runner` now log at WARNING level (`logger.warning`)
    instead of `print`-ing `[WARN] …` with the severity baked into the message
    text.

### Fixed

- **Concurrent runner-state writes no longer race on a shared `<name>.tmp`**
  (#797). Each of the seven runner-state writers wrote to a fixed sibling
  `<name>.tmp` before the atomic rename, so two writers racing on the same
  target could clobber each other's temp file. Each now writes to a unique
  temp path via the `atomic_write_text` helper; the per-session quota group
  was extracted to `_session_quota.py` to keep the module under the line cap,
  and a regression test covers the concurrent-writer case.

## [0.24.1] - 2026-07-20

### Fixed

- **The v0.24.0 quota fail-loud hard-blocked `sac agents restart` and its own
  documented fix did nothing.** The boot picker reads the RUNTIME
  `~/.scitex/agent-container/runtime/quota-cache.json`, but `sac accounts
  refresh-quota-cache` defaulted to the LEGACY `~/.scitex/quota-cache.json` — so
  when the picker went blind (a transient stale-cache window), its error told
  the operator to run `refresh-quota-cache`, which populated a file the picker
  never read, leaving the restart hard-blocked (2026-07-20: `sac-restart
  scitex-dev`). The populator's default and the apptainer bind now resolve to
  the SAME runtime path the reader reads first, so the fail-loud's actionable
  hint actually clears the block. A path-SSOT test (`test_quota_cache_path_ssot`)
  pins writer-default == reader-first-candidate == bind so a re-split goes red.

## [0.24.0] - 2026-07-20

### Changed

- **sac records its own operational events, and no longer writes into a
  third-party application's store.** sac's unattended passes — the fleet
  reconciler, the auth-heal login-expired restarter, the host-sync drift check,
  the worktree GC, the accounts refresh — decide things about the fleet every
  few minutes, forever, with nobody watching. Their verdicts went to stderr and
  into another application's data store. Neither is sac's own record: the stderr
  line lands in a journal nobody opens (which is how a dead cron job stayed dead
  for 49 days), and a store sac does not own can be absent, unwritable or
  renamed — and when it is, sac retains no account of what its own timers
  decided. An unlogged decision is an undebuggable one.

  New `_events/` package: an append-only JSONL log of what sac observed and
  decided, in sac's own vocabulary (`pass-completed`, `subject-degraded`,
  `subject-unknown`, `subject-recovered`, `self-impaired`, `self-recovered`),
  following the shape `_authevents/_log.py` already set. Default
  `<runtime>/sac-events.jsonl`, relocatable with `SAC_EVENT_LOG`, resolved per
  call. Fail-open but never silent — a failed write always prints loudly.

  The four alarm modules each carried a near-identical private copy of the same
  routing helpers; all four are replaced by one shared implementation
  (`_events/_verdicts.py`), removing roughly 240 lines of duplication.

  Interface changes: `reconcile_pass()` / `auth_heal_pass()` take `events_path`
  where they took `store`; the `alarm` block of `sac host sync --json` and
  `sac worktree gc --json` now uses the uniform keys
  `degraded` / `unknown` / `recovered` / `failed`.

  `tests/scitex_agent_container/test__card_package_boundary.py` enforces the
  boundary with an AST scan asserting the importer set EXACTLY equals the two
  files still permitted, so both a new import and a stale allowance go red.

### Fixed

- **The account picker booted an agent onto a quota-exhausted account when the
  quota cache was empty.** It collapsed UNKNOWN quota into "OK" (constitution
  §2 — unknown is a third state, never a pole), kept a blind pin, and read
  `5h=? 7d=?` — on 2026-07-20 scitex-cards could not run after a plain restart
  because the picker kept selecting the exhausted pinned account.
  `pick_healthy_account` gains `require_quota_evidence`: a blind pin rotates off
  toward a known-headroom account, and a fully-blind pick fails loud with an
  actionable `sac accounts refresh-quota-cache` hint. The boot preflight gates
  it on `quota_cache_present()`, so a host WITH a cache whose populator produced
  nothing fails loud, while a cache-LESS host (fresh install / CI /
  quota-cron-less Spartan node) still degrades to freshness-only and boots — the
  documented never-block invariant is preserved. The health-probing layer moved
  to `_creds/_account_health.py` (behaviour-neutral extraction).

## [0.23.0] - 2026-07-20

### Fixed

- **`sac agents restart` inside a container reported success while restarting
  nothing.** The plain restart path decided whether to broker to the host's
  `sac listen` by INSPECTING AN EXCEPTION MESSAGE: it fell back only when the
  local restart raised an error containing the literal substring
  `"not found in registry"`. Local resolution has two legs — a registry row OR a
  resolvable spec — and specs are bind-mounted into every container, so the spec
  leg succeeded, nothing raised, the handler was never consulted, and the restart
  ran locally inside the SIF where it cannot touch the host's tmux session. It
  then printed `Agent 'x' restarted` and exited 0. The broker fired only for
  agents that did not exist at all. Measured: restarting a real agent from a
  container returned rc=0 with no `POST /agents/<name>/restart` in the host
  listen log and the target's pid unchanged 70 minutes later.

  Two faults, one refactor. Gating control flow on a substring of an error
  message is fragile (a reword silently disables the broker) and it INVERTS the
  logic (the fallback requires a failure that the silent success prevents).
  Both the plain and the `--fresh` path — which used a second, different
  predicate — now ask one readable question, `must_broker_to_host()`: *am I
  inside an apptainer SIF?* That is the same rule the start path already uses,
  and the same one the host's restart handler assumes when it strips the SIF env
  markers from the child it shells. In a SIF with no reachable listen the restart
  FAILS LOUD; there is deliberately no fall-through to the local no-op.

- **A restart that changed nothing no longer reports success.** `rc=0` meant
  "the call returned", never "the state changed" — the exit code was
  byte-identical between the no-op and a real restart. A locally-performed
  restart now captures the agent's identity-of-run
  (`<runtime-dir>/<agent>/instance_id`, a uuid7 minted at launch) before and
  after, and refuses to report success unless it CHANGED. The verdict is a
  ternary, never a binary: `true` (a new run exists), `false` (the run is
  unchanged, or gone entirely — both definitive, we held the before-evidence),
  and `null` (no marker either side — no evidence, so the verdict abstains
  rather than inventing a failure). It rides the `--json` envelope as
  `verified` / `verified_reason` / `run_before` / `run_after`; a brokered
  restart relays the HOST's verdict rather than re-deriving one it cannot see.

- **Restart routing is now logged.** Whether a restart was handled locally or
  brokered — and why — is appended as JSONL to
  `<runtime-dir>/logs/restart_decision.log` before any work starts, plus an
  outcome line after. Previously the fact that no request had been sent anywhere
  was recorded nowhere: the listen log can only show what ARRIVED.

- **The version lie, caught by a test instead of by an incident.** `pyproject.toml`
  is bumped to `0.23.0`, and a guard now fails CI whenever the CHANGELOG lists
  pending work under `[Unreleased]` while the declared version is one the
  CHANGELOG has already shipped.

  This is the third occurrence. `v0.21.22` was released to "stop the version lie
  (21 PRs shipped under a spent number)". `v0.22.1` was released because #771's
  `srun` fix never reached the machine — the installed wheel still held pre-#771
  bytes, `grep -c -- --input=none` returned 0, and its version read `0.22.0`
  *because the version was never bumped when #771 merged*. Both were repaired by
  hand, and neither left anything behind that would notice a third time.

  The third time arrived hours after the second: PR #782 merged 1691 lines and a
  new `[codex]` extra onto `develop` while `pyproject.toml` still read `0.22.1`,
  a version already published to PyPI. Installs key their build-wheel cache on
  `(name, version)` rather than on content, so `--force-reinstall` is free to
  serve the published wheel back, report success, and ship none of the new work.
  The version string cannot distinguish the two; only the bytes can.

  The guard is file-only — no network, no git, no tags — so it cannot flake on
  the GPFS-backed runners that have been dropping `_work/_temp` files out from
  under `actions/checkout`. It ships with controls that exercise the predicate
  against the incident state and its bumped counterpart, because a check that has
  never been observed to go red is a hope with a docstring on it.

### Removed

- **The fleet-default pre-stop rescue is ABOLISHED** (operator, 2026-07-19:
  「rescue 一切やめましょう」). `_lifecycle/_pre_stop_rescue.py` and
  `_lifecycle/_pre_stop_rescue_git.py` are archived to `.old/`, the call site
  in `_lifecycle/_stop.agent_stop` is gone, and stopping an agent now leaves a
  dirty worktree exactly as dirty as it found it.

  **Its central contract was enforced against the wrong verb.** The module
  docstring promised "no code path can publish on the agent's behalf" and
  there was deliberately no push primitive — yet rescue commits are reachable
  from `origin/develop` today. The leak was never a push. On a NON-protected
  topic branch the rescue committed IN PLACE; that branch later became a PR
  and was merged normally, carrying the rescue commit into `develop`. A
  no-push guard cannot stop a commit riding a legitimate merge. Verified with
  `git branch -a --contains`: `5340014c` sits on
  `fix/restart-preflight-auth-before-stop` and `1042139e` on
  `feat/a2a-default-communicate-and-role-visibility` — feature branches, not
  the `rescue/` side-branches the design assumed.

  **The damage was real.** Rescue commit `37d83977` (2026-07-01), an ancestor
  of both `develop` and `main`, committed nine `mode 160000` gitlinks under
  `.tmp-audit/` with no `.gitmodules`, breaking `actions/checkout` on every
  run of every workflow until PR #769 removed them. That is the generic
  failure, not bad luck: a broad `git add -A` over an agent's dirty tree
  sweeps up whatever happens to be sitting in it.

  **Nothing else depended on it.** `_state/worktree_safety.is_safe_to_reap`
  independently refuses to reap any worktree whose `git status --porcelain` is
  non-empty, so the lead-learnings/19 prune-destruction window stays closed
  without the rescue; the rescue only ever changed whether the work was
  already committed, never whether the janitor could destroy it. Uncommitted
  work also still survives a restart on its own — `workdir` is a host bind
  mount.

  Regression guard: `tests/scitex_agent_container/_lifecycle/test__stop_no_rescue.py`
  asserts HEAD is unmoved across a stop with a dirty topic-branch worktree
  (RED against the pre-removal code), with controls that the stop still
  succeeds and the runtime still tears down.

  The `<git-dir>/sac-owner` stamp written by the `WorktreeCreate` baseline
  hook is **retained but now has no consumer** — its only reader was the
  rescue's ownership gate. Kept because the write is one cheap out-of-tree
  file and the hook is a baked baseline asset; its docstring now says plainly
  that no ownership gate is enforced anywhere.

### Added

- Add `spec.claude.provider: codex` for keeping Claude Code as the harness
  while routing model calls through scitex-genai's ChatGPT Codex subscription
  gateway. The new `[codex]` extra installs the gateway, and `sac accounts
  list` discovers provider-qualified accounts from SAC's OpenAI store.

- Add `sac accounts sync-openai` and show collected OpenAI Codex/ChatGPT
  accounts without exposing tokens or API keys. The combined table and JSON
  account list distinguish identities such as `openai:person-example-com` and
  `claude-code:person-example-com` while preserving existing JSON fields.

## [0.22.1] - 2026-07-19

### Fixed

- **The SIF bake ran a script the fix had never reached** (follow-up to PR #771).
  #771 correctly identified that an unguarded `srun` was eating the bake script
  off its own stdin, and added `--input=none` to all three `srun` calls. The next
  real bake failed *identically* — build complete, `.partial` left, no
  `SAC_BAKE_RESULT`, and `bake-remote FAILED:` with nothing after the colon.

  The script that ran was never the fixed one. `sac image bake-remote` pipes the
  script off the **installed wheel**, and the installed wheel still held pre-#771
  bytes: `grep -c -- --input=none` on it returned **0**, with all three `srun`
  calls unguarded at lines 223, 266 and 279. Its version read `0.22.0` — and so
  did the checkout, because the version was never bumped when #771 merged. A
  wheel cache keyed on `(name, version)` had served the stale build straight back
  through a `--force-reinstall`. **The version string could not tell the two
  apart; only the bytes could.**

  Three changes, because each half failed on its own:

  - `version` is bumped to `0.22.1`, so the cache key moves with the fix. A
    merged fix that cannot reach a machine is not deployed.
  - `run_remote_bake` now **preflights the script it is about to pipe**
    (`unguarded_srun_invocations`) and refuses to bake when a guard is missing,
    naming the offending file, the installed version, the exact line numbers and
    the cache-busting reinstall that fixes it — instead of spending an hour of
    standing lease producing another orphan `.partial`.
  - Bake failures now **carry their evidence**. `bake-remote FAILED:` composes a
    self-contained headline (a bare colon is invisible to the grep an operator
    actually runs), and the reason carries the remote's exit status, the last
    line of its stdout and the tail of its stderr. Previously `run_remote_bake`
    discarded `returncode` and `stderr` entirely, so a failure that knew it had
    failed could not say why. That is how this bug survived six silent runs.

  Verified against the real artifact: the new preflight, run on the actual stale
  script still installed on the master, reports all three unguarded calls.
## [0.22.0] - 2026-07-19

### Added

- **A single collected fleet AUTH-EVENT log (`sac auth-events`)** (PR #763). Operator,
  2026-07-18: 「サーバーが落とすんだから、ログを取ればいいんじゃないですか？」 — the
  server is what drops us, so log it. New `_authevents` package: an append-only
  JSONL rail at `<runtime>/auth-events.jsonl` (beside `auth-heal.log`), one line
  per auth event, with UTC ISO timestamp, agent, event type, HTTP status,
  account and free-text detail. It **OBSERVES ONLY** — no detector, no
  restarter, no remediation; `auth-heal.py` keeps owning that.

  **Attempt and outcome are SEPARATE records, joined by `attempt_id`.** This is
  the point, not a detail: `auth-heal.log` carried 169 `-> auto-restart` lines
  over seven days whose `age=` field never reset (one reached 262200s = three
  days). Each stated an INTENT in the grammar of an EFFECT, and nothing existed
  that could contradict one. `unresolved_attempts()` now answers "which restarts
  were attempted and never shown to work" — covering both an outcome that says
  `succeeded: false` and an outcome that never arrived. The suite
  mutation-proves the separation: collapsing the two emissions into one combined
  "restarted" event turns four tests red.

  **The rotation event was never missing — it was unjoined.**
  `_account._rotation_audit` has recorded every credential rotation to
  `<accounts-store>/rotation-audit.jsonl` for weeks. Checked against the
  2026-07-18 incident, the last record before six agents died at ~19:30 JST
  reads `10:31:28 UTC` — the deaths, to the minute. So this PR adds **no second
  rotation writer**; `_authevents._timeline` PROJECTS that existing audit at
  read time, leaving `rotation-audit.jsonl` the single source of truth (and its
  fingerprint-only security contract intact) while putting rotations and their
  consequences in one ordered reading.

  Fail-open throughout: every write is best-effort and returns a bool, so an
  unwritable log can never abort the restart or refresh it observes. Fields are
  tri-state — an undeterminable account is written as `null`, never guessed and
  never omitted, since an absent key and an unknown value are different facts.
  No `http_status` is synthesised from a "Login expired" banner: Claude Code
  renders ANY 401 that way, sometimes when nothing expired, so a banner is
  recorded as a banner.

- **One state shape for a peer agent — every signal `True`/`False`/`None`
  (`sac agents state`, `_agentstate`)** (PR #766). Every failure of the
  2026-07-17/18 fleet incident was an UNKNOWN collapsed into a pole. The signals
  were never the bug — that night's own restart log already printed
  `delivery[unknown], process[dead], heartbeat[alive], registry[unknown]`,
  tri-state and correct — and the verdict collapsed anyway. What was wrong was
  the COMBINING, hidden at every call site, each folding whatever subset it
  happened to hold.

  `_spec.py` declares the signal set and which signals are LOAD-BEARING and
  DECISIVE, so adding a criterion is a spec change rather than an edit at N call
  sites. `_state.py` is the frozen `AgentState` dataclass: nine flat named
  predicates, each `Optional[bool]`, plus a per-signal reason map and the RAW
  captures they were read from — the shape never varies, and a non-bool raises
  rather than evaluating as a pole. `_assess.py` is THE single pure fold: True =
  every load-bearing signal healthy; False = one refutes with NO signal unread;
  None = something load-bearing is unread, and the output NAMES which one.
  `_journal.py` archives each reading to `<runtime>/agent-state.jsonl` with the
  full pane captures and the ps line — truncation is MARKED, rotation RENAMES
  and never condenses, because a verdict cannot be re-examined after the fact
  but a capture can.

  Two properties are the point. **Silence becomes a value**: a missing agent is
  an all-`None` row that assesses UNKNOWN, not an absent row that reads as fine
  — the shape that let scitex-hub sit login-expired unnoticed. And
  **disagreement becomes visible**: `auth-status` and `list`, asked minutes
  apart on one host, returned 12 agents and 11, with a live tmux session and a
  live pid on an agent the registry called `defined`; that is now one row
  showing `is_tmux_live=True` beside `is_registry_active=False`.

  Mutation-proved, not asserted: collapsing the `if unresolved:` branch in the
  fold turns 24 tests RED (77 still passing, so the gates are not trivially
  red). Builds ON #758 rather than duplicating it — `_adapt.states_from_detection`
  projects its `DetectionOutcome` + `Roster` into this shape, and the suite pins
  that the projection reproduces the detector's own partition so the two cannot
  drift.

### Fixed

- **`never-stop-when-task-remains`: exit 2 is not a verdict — gate it on a
  parseable payload** (PR #768). The hook shelled out to `scitex-cards may-stop`
  and read exit 2 as "work remains". Exit 2 is ALSO the universal CLI
  usage-error code, so on any host whose scitex-cards predated the verb, click's
  `No such command 'may-stop'` exited 2 and was consumed as an affirmative
  BLOCK — with the usage text forwarded as `reason`, which Claude Code hands
  back to the agent as its next instruction. Agents were told, repeatedly, that
  they may not stop because of an error we could not interpret. The fail-open
  path was never reached: the subprocess did not fail, it answered with a number
  that meant two different things.

  rc=2 now blocks ONLY when stdout also parses as the expected verdict (a
  `runnable` key); rc=2 with empty or unparseable stdout is UNKNOWN and fails
  open, loudly. `reason` is composed strictly from the parsed payload — raw
  stderr never reaches it, since an unstructured channel carrying deprecation
  notices and usage errors must not become an instruction. Volatile fields
  (`idle_seconds`) are excluded so the loop-guard signature is stable and the
  guard can actually trip; it could not before, because the reason moved every
  turn.

  A SECOND defect in the opposite direction was found while fixing: `may-stop`
  answers in its OWN schema (`{agent, runnable, items, idle_seconds}`) with no
  `decision` key, so `payload.get("decision") == "block"` was false and the gate
  ALLOWED every stop on hosts where the detector works correctly — the feature
  was inert wherever it was not harmful. The suite hid this by only ever feeding
  it hook-protocol JSON the detector never emits; fixtures are now captured from
  real runs. Diagnostics now report the argv executed, the resolved absolute
  binary, and the version it claims, and `MIN_CARDS_VERSION` states the floor
  rather than leaving skew to be discovered by an agent that cannot stop.

- **CI: drop 9 committed `.tmp-audit` gitlinks that made checkout re-clone every
  run** (PR #769). `develop` and `main` carried nine mode-160000 gitlinks under
  `.tmp-audit/` with no `.gitmodules`, swept in by the 2026-07-01 rescue autosave
  commit whose broad `git add` ran over a checkout with an unignored
  ecosystem-audit scratch dir. A gitlink with no mapping makes `git submodule
  status` fatal; `actions/checkout` runs that on every job, reads the fatal as
  "Bad Submodules found", and DELETES AND RE-CLONES the whole workspace — every
  run, every runner. On self-hosted Spartan runners sharing one filesystem that
  is not merely slow: it widens the window for the shared-FS races (ESTALE on
  the toolcache, locked `_temp` file-command files) that actually turn runs red.
  Verified: a clean checkout of develop reproduced the error byte-for-byte
  (rc=128); afterwards `git submodule status` exits 0 with no output.

- **Recipes: a floor alone does not upgrade — `-U`/`--upgrade` so the routine
  bake installs LATEST** (PR #765). Unpinning was only half of "a routine bake
  must pick up new code". Every requirement in both recipes is already a FLOOR,
  but a floor that is ALREADY SATISFIED is a no-op: uv/pip leave the installed
  build in place and exit 0. That is exactly the steady state for the `:scitex`
  layer, which bootstraps `From: ./sac-base.sif` and therefore INHERITS base's
  venv with every scitex package already present — so without `-U` a rebake
  re-resolves nothing, reships yesterday's packages, and reports success. A
  FRESH-base bake happens to work either way, which is why this went unnoticed.
  Operator ruling (2026-07-17): 「pin 止めしてたら routine 焼きする意味ないですからね」.
  The bake now runs on a timer, so the silent no-op was live, not theoretical.
  Both sac local-source installs are deliberately unchanged (`--reinstall-package`
  / `--force-reinstall --no-deps` are the stronger, content-correct levers), and
  the embedded freshness-gate heredoc still hashes identically in both `.def`
  files.

- **Security: make the creds-watch change key see a same-size token rotation**
  (PR #761). `creds_watch._signature` returned `(st_mtime, st_size)` — an
  equality key built from a float-second mtime, so two writes inside one
  timestamp granule with the same length compare equal and the watcher concludes
  nothing changed. That is not hypothetical for this file: a rotated token bundle
  is the SAME LENGTH as its predecessor (measured on this fleet, the live
  credential and its immediately-preceding `.bak` are both exactly 1102 bytes, as
  is a backup from four days earlier), so `st_size` cannot see a rotation at all
  and the timestamp was the only real term. Because a shared-account
  `refreshToken` is single-use — one rotation invalidates every co-tenant's
  in-memory token — a watcher that can miss a rotation is a watcher that cannot
  warn anyone. The key is now `(st_mtime_ns, st_size, st_ino)`.

## [0.21.26] - 2026-07-18

### Added

- **Periodic Spartan-side SIF bake + master pull/verify/atomic-swap (`sac image
  bake-remote`, `sac.spartan-sif-bake` timer)** (PR #739). Per the operator's
  2026-07-17 directive: bake fresh SIFs on Spartan and rsync them to the master,
  so the master gets fresh images without spending its own CPU.
  `containers/spartan-sif-bake.sh` is wheel-shipped and ssh-piped — nothing is
  deployed to Spartan — and resolves the standing CPU lease BY NAME, runs
  `srun --overlap` steps (never `sbatch`, never a login node), and gates on
  quota (an UNKNOWN quota is a failure, not a pass), the `.def` `%post` gate and
  an artifact symbol probe. The master leg pulls to a dot-prefixed `.incoming`
  name, RE-VERIFIES independently (sha256 against the remote sidecar plus the
  same symbol probe through local `apptainer exec`), then does an atomic
  double-symlink swap and keep-3 prune. A failed leg leaves the live image
  untouched and exits non-zero. The bake emits a single machine-readable
  `SAC_BAKE_RESULT` verdict (BAKED/SKIPPED/FAILED — absence is a distinct
  NO_RESULT state, not an implied pass). This PR also completes the
  `scitex-todo` → `scitex-cards` rename inside the `%post` gates: #734 flipped
  the install pins but left `md.version("scitex-todo")` and the dist-count loop
  on the old name, so the FIRST CLEAN bake died on `PackageNotFoundError` —
  earlier master bakes had only passed via a lingering pre-rename `.dist-info`.

- **sac REGISTERS scitex-cards' Stop hook, so an agent cannot sit idle while its
  board holds runnable work** (PR #755). The invariant: idle-with-work-pending
  must be unreachable BY DESIGN, not a state detected afterwards and repaired.
  On 2026-07-18 scitex-hub sat idle at its prompt for 80+ minutes holding 5
  `in_progress` cards and the OPERATOR noticed it twice; a notification changed
  nothing, because a stopped agent reads nothing. That is the structural flaw in
  every notify/sweep design — the repair arrives at the one moment its subject
  cannot act on it — so the trigger fires at the only instant the agent is still
  running: turn end. **The ownership boundary is the point of this change.** The
  first cut parsed scitex-cards' stdout JSON *and* their numbered stderr hints,
  making their output an API they could not change without breaking us — the
  exact coupling that was deleted in the other direction when cards' bridge was
  killed for depending on sac. We removed their dependency on us and then
  quietly built ours on them. The agreed split: **scitex-cards ships the hook
  EXECUTABLE** and emits the Stop-hook JSON itself (both ends of that contract
  are theirs); **sac REGISTERS it** — settings materialisation, deployment to
  every agent, the de-dupe algebra, the loop guard, fail-open. The parsing layer
  is gone (−2,115 lines net on the feature's own files); sac now reads only the
  Claude Code hook protocol, which both sides already target, and forwards their
  payload verbatim including unknown fields, so cards can evolve their output
  with no sac release. Three states, never two: allow / runnable / unknown — an
  exit 2 we merely failed to PARSE is still runnable and still blocks (the exit
  code already proved work exists); only a genuinely unreadable detector yields
  unknown, which ALLOWS the stop and logs loudly. Loop guard N=3 on consecutive
  blocks with an identical opaque block text; on trip it alarms and allows,
  because an agent that can never end its turn is a worse failure than an idle
  one.

### Fixed

- **A login-expired pass can no longer report a fleet it never read
  (`Verdict.UNOBSERVED`)** (PR #758). The detector computed a correct
  three-state verdict and then threw two of the states away:
  `detect_login_expired` returned `list[str]`, so `unknown` (pane unreadable)
  had nowhere to go and was dropped, and `exit_code()` fell through to a bare
  `return 0`. An empty report therefore meant BOTH "we checked everything and
  all is well" AND "we observed nothing at all" — and systemd recorded
  `Result=success ExecMainStatus=0` on every one of those passes. The population
  was collapsed the same way: `capture_live_panes` built its keys from live tmux
  sessions, so an agent whose session was gone never became a key and could not
  be reported as anything — **the enumeration WAS the population, which made
  absence invisible by construction.** Now a frozen `DetectionOutcome` carries
  auth_failed / ok / unknown out of the detector in buckets that partition the
  input (nothing handed in can vanish); `Roster` + `registered_agents()` supply
  an independent population reusing fleet-reconcile's own registry enumeration
  rather than a second source of truth, and a registry we cannot enumerate is
  `readable=False`, never an empty roster — an empty roster would silently
  certify that nobody is missing. `exit_code()` reserves 0 for "every roster
  agent was observed and none is wedged"; UNOBSERVED joins BUDGET_UNKNOWN at 2.
  The alarm no longer resolves an escalation card for an UNOBSERVED agent:
  clearing a card on a reading we never took is a false all-clear in its most
  durable form. Only `auth_failed` still authorises a restart.

- **`--force` is propagated end to end, and a no-op restart reports
  `restarted: false` instead of lying** (PR #756). An in-SIF RESTART could
  report success over an agent that never cycled. `agent_restart` calls
  `agent_start(force=True)` precisely because a restart must REPLACE the
  process, but the in-SIF broker fires BEFORE that force is consulted locally
  and had no `force` parameter at all, so the flag was silently dropped at the
  container boundary. The host then ran a plain, unforced
  `sac agents start <name>`, hit the idempotent "already running → no-op"
  branch, printed `SUCC: <name> started` and exited 0 — while the API answered
  `{"restarted": true, "dispatched": false}` over a process whose pid never
  changed, so a caller counting rc=0 marked an unrestarted agent as rolled.
  (Observed in the scitex-storage runtime dir, STARTUP_FAILED 2026-07-12,
  `phase=post_ack_liveness kind=post_ack_no_apptainer_pid exit_code=0`: because
  no container launched, no `apptainer_pid` was ever written, which is what
  tripped the post-ack probe.) `force` now crosses every hop through to the host
  handler's `--force`, emitted only when truthy so a pre-fix host ignores the
  absent field. The no-op branch returns a tagged `NOOP_ALREADY_RUNNING` that
  stays truthy — an idempotent `sac agents start` IS a success, and downgrading
  it would invent the mirror-image lie — but now carries WHY, so a caller whose
  contract is "the process must have CYCLED" can tell the two apart.
  `sac agents restart` reports `restarted: false` with
  `reason: "already-running"`, a hint naming the `--force` recovery, and a
  non-zero exit.

## [0.21.25] - 2026-07-18

### Added

- **A fleet-default env layer — ONE variable can now reach every agent without
  editing N specs in another repo** (`runtimes/_fleet_env.py`, PR #754). Before
  this the only path from config to container env was `spec.env`, so a
  fleet-wide flag meant editing every spec — and the specs live in the dotfiles
  repo, not here, which is why fleet-wide flags never happened. Precedence,
  lowest → highest: `FLEET_DEFAULT_ENV` (sac's declared data) → `config.yaml`
  `spec.fleet_default_env` (operator, host scope) → `spec.env` (per-agent,
  **always wins**). Unlike `_layer_merge.deep_merge_layers`, which RAISES on a
  scalar collision (correct for `to_home` peer layers, where each key is owned
  by exactly one layer), a collision here is the feature: a default exists in
  order to be overridden, so this follows the `_envrc` cascade idiom and logs
  overrides at INFO instead. The defaults are DATA — no sac logic names a
  consumer, and per-agent opt-out needs no new mechanism (set the key in
  `spec.env`, or `""` to neutralise). Seeded with `SCITEX_CARDS_DUAL_WRITE=1`
  and `SCITEX_CARDS_READ_BACKEND` set to the retired engine.

- **`auth-heal` is declared as a `kind="timer"` JobSpec (`sac.heal-agent-auth`)
  instead of a hand-written crontab line** (PR #753). The cron line was
  temporary BY CONSTRUCTION: `~/.dotfiles/src/.cron/copy_crontab` installs the
  tracked manifest WHOLESALE, so any line absent from `.crontab_list` is erased
  on its next run — and auth-heal has no line in that manifest at all, which is
  why the wrapper exporting `SAC_SECRETS_ENVRC` kept reverting. `kind="timer"`
  materialises a systemd `--user` timer with `Persistent=true`, so a window
  missed while the host slept fires on resume — the property a crontab line
  never had, and the one a laptop fleet needs most. Both `ExecStart` tokens are
  absolute, because a systemd `--user` unit's minimal PATH would otherwise
  resolve the script's `#!/usr/bin/env python3` to the SYSTEM python rather
  than the 3.11 venv the fleet runs on. **DEPLOY GATE:** this overlaps
  `sac.restart-login-expired-agents`, which reimplements this job's `scan_tui`
  natively. Declaring both is safe — a JobSpec is inert until `ecosystem up`
  installs it — but only ONE may ever be ENABLED, or two restarters with
  independent debounce state run on one fleet. Documented on both specs and
  pinned by a test.

### Fixed

- **The bake shipped pre-#742 sac through four consecutive green builds — three
  defects, all closed** (`apptainer-base.def` / `apptainer-scitex.def`, PR
  #752). (1) `%files` NESTING, the root cause: apptainer copies INTO an
  existing destination dir, so a base that already baked
  `/opt/scitex-agent-container-src` made the scitex layer's copy land nested,
  leaving the OUTER stale tree as the one uv built (measured in-image:
  outer=1edf17d0 pre-#742, nested=1e4870fd #742, installed=1edf17d0). Now
  flattened deterministically, then fail-loud if still nested. (2) PIP FLAGS
  PASSED TO UV — `--no-cache-dir` / `--force-reinstall` are pip spellings that
  uv does not honour as cache-bypass, so it reinstalled a cached stale wheel
  (the cache is keyed on name+version, and sac's version does not advance
  per-commit); uv's lever is `--reinstall-package`, which the recipe's own
  comment already named and never applied. (3) CONTENT-ASSERT FALSE-GREEN — it
  resolved the installed tree via `scitex_agent_container.__file__`, which
  during `%post` can point at the STAGED tree, comparing it to itself and
  passing regardless; now resolved from sysconfig purelib and fail-loud when
  sac is absent from site-packages or both operands resolve to one directory.

- **The build-time freshness gate compares shared `.py` CONTENT, not whole-tree
  set equality** (PR #751). PR #749's gate hashed the whole installed `.py`
  tree and required it to equal the staged-source tree-hash. That is a set
  equality and it false-positived: the installed package tree legitimately
  differs AS A SET from the source tree (the wheel excludes/relocates some
  `.py`), so a CORRECT build still FAILED — the bake was right, the assert
  lied, and it blocked EVERY bake. Now a per-file intersection compare: key
  each tree's `.py` by its package-relative path, compare content only for
  files present in BOTH, and ignore files in only one tree (packaging
  set-difference, not staleness). A real stale wheel still trips it, and a
  misalignment guard fails loudly below 50 shared files.

- **The pre-stop rescue only commits worktrees it OWNS** (PR #747). On a SHARED
  checkout (the scitex-cards lane runs 4 agents over one physical checkout)
  `.git` / `.worktrees` / `git worktree list` are shared, so the rescue walked
  peers' worktrees and committed them under the stopping agent's identity
  (observed 2026-07-17: chat committed gui's tree). The push half was already
  removed in #743; this closes the residual local mis-attribution. The
  ownership marker lives OUT of the working tree at `<git-dir>/sac-owner` so
  `git add -A` can never stage it; the `WorktreeCreate` hook stamps it, and a
  three-state `_ownership_allows()` gate DEFAULT-DENIES every `.worktrees/*`
  child whose owner mismatches OR is absent.

- **The `scitex-todo` → `scitex-cards` rename is finished at the surfaces the
  operator actually sees** (PR #754). Contracts with the deployed `.mcp.json`
  keep dual-name tolerance on purpose — a live fleet is rolled one agent at a
  time and that file is not sac's to flip, so a hard rename would classify
  every not-yet-migrated agent's HEALTHY board MCP as absent and manufacture a
  false alarm: `_mcp/_healthcheck.py` gains `SERVER_ALIASES` (a legacy key
  still resolves, reported under the canonical name) and
  `runtimes/_mcp_reliability.py` carries both spellings. Free-form display
  strings (`_listen/_card_event_delivery.py`, `_listen/_notify.py`) are
  straight flips. `BASE_REQUIRED_SKILLS` is deliberately NOT changed — it names
  a skill directory that only exists under the old name, and flipping it would
  put a nonexistent skill into every agent's CLAUDE.md.

- **A bot-less agent no longer ships a `claude-code-telegrammer` MCP entry that
  fails every boot** (`prune_tokenless_telegrammer_mcp`, PR #754). The shared
  baseline `.mcp.json` declares the telegrammer for every agent, so an agent
  with no bot launched it with an empty token, cct correctly refused, and the
  panel carried a permanent failed row — fail-loud that is right for a
  MISCONFIGURED agent and wrong for a deliberately bot-less one, and once the
  entry exists the two are indistinguishable. Wired into
  `_to_home.deploy_to_home` AFTER `ensure_cct_bot_token`; the ordering is
  load-bearing and is asserted end-to-end rather than in a unit test that would
  pass even with the call at the wrong point.

## [0.21.24] - 2026-07-18

### Added

- **`sac agents restart-login-expired` + a `sac.restart-login-expired-agents`
  timer — federated auto-restart for LIVE agents wedged behind a frozen "Login
  expired" banner** (PR #748). This is the half `sac.fleet-reconcile` leaves
  alone (reconcile only touches DEAD / no-session corpses). Detection is
  READ-ONLY and 2-run-corroborated (reuses the `sac agents auth-status`
  matcher, so a banner that MOVED between the two captures counts as working
  and is never restarted); restart goes through the pool-loading
  `agent_restart` path under reconcile's exact rate limits (30-min/agent
  debounce, <=2/agent/hour, <=10/pass); an agent still wedged after the cap
  gets an idempotent scitex-todo escalation card, never an infinite bounce. New
  `_authheal/` package (`_detect`/`_pass`/`_alarm`) with its own history file
  so the two restarters' debounces stay independent. **DEPLOY GATE:** the timer
  is PR-only and must NOT be enabled on a host until that host's legacy
  `auth-heal.py` `scan_tui` is retired — enabling both is a double-supervisor.
  Documented in `_jobs_plugin`, `_pass`, and the CLI help.

- **A guarded, fail-soft `direnv allow` is appended to every agent's default
  `startup_commands`** (PR #745). `load_v3` (the single `load_config`
  chokepoint) appends
  `command -v direnv >/dev/null 2>&1 && [ -f "$PWD/.envrc" ] && direnv allow "$PWD" || true`,
  so a project's non-secret `.envrc` surfaces in-container fleet-wide and is
  VISIBLE in the spec (`AgentConfig.startup_commands`) rather than buried in
  launch code. `$PWD` is the agent workdir at run time (the `bash -lc` wrapper
  inherits apptainer's `--pwd`, and no `cd` is emitted first). The guard skips
  silently when direnv is absent or the workdir has no `.envrc`; the trailing
  `|| true` never breaks boot; it is idempotent (a spec that already runs
  `direnv allow` is not doubled) and appended, not prepended, so an authored
  `startup_commands[0]` keeps its position. Secrets/identity stay
  sac-direct-injected and are never routed through direnv.

### Fixed

- **The bake pipeline now ships the staged source, not a stale uv wheel**
  (`apptainer-base.def` / `apptainer-scitex.def`, PR #749). uv's built-wheel
  cache is keyed on (name, version), and sac's metadata version does not
  advance per-commit, so the sac-source install could serve a byte-identical
  STALE wheel from a prior bake instead of rebuilding the newly staged tree
  (two independent bakers confirmed a green build shipping pre-#742 code).
  `--no-cache-dir` on the sac install forces a fresh build from source; a
  generic installed-vs-staged content assert (sha256 of the installed vs staged
  `.py` trees) folds into both freshness gates and fails the build if they
  differ, naming no feature so a rename never breaks it; and base.def's gate is
  migrated off the old `scitex-todo` dist name onto `scitex-cards` (now a
  metadata-only shim), fixing a `PackageNotFoundError` and the latent twin bug
  in scitex.def's dist-count loop.

- **The CCT bot-token pool no longer folds EMPTY on a caller with
  `SAC_SECRETS_ENVRC` unset** (PR #748, class fix). `sac start`/`restart`
  TRUSTED the caller's env for the token pool, so a cron / raw-ssh /
  federated-timer restart with the var unset stripped Telegram tokens (the root
  cause of the 2026-07-17 CCT token-stripping incident).
  `runtimes/_envrc.resolve_secret_files` now falls back to the canonical
  `$HOME/.bash.d/secrets/010_scitex/*.src` default (the same the listen-unit
  installer computes) when the var is unset, and `_cct_token_pool._pool_env`
  uses it — so ANY caller re-resolves the token, fixing the whole class rather
  than just the timer.

- **A `to_home` deploy now replaces a leftover symlink destination instead of
  writing THROUGH it** (`_clear_readonly_dst`, PR #746). For a symlink dst the
  clear step used to leave the link untouched, so `shutil.copy2` /
  `Path.write_text` followed it: a leftover host-merge link corrupted the
  operator's real host file with agent-interpolated content, and a dangling
  link made `copy2` raise `FileNotFoundError` and abort the deploy. This is the
  unguarded sibling of the same-file guard added for INCIDENT 2026-07-02
  (`_dst_resolves_to_source`, which only covered a link pointing back at the
  SOURCE). `_clear_readonly_dst` now UNLINKS a symlink dst so the write lands a
  real, hermetic file; the legitimate symlink-back-to-source case is still
  short-circuited earlier. Regression covered with real files (no mocks).

## [0.21.23] - 2026-07-18

### Added

- **Inert-feature detector (`_jobs_audit`) — a declaration with no live
  counterpart now fails a REQUIRED gate.** Four features shipped in one night
  (2026-07-17) with PRs, tests and ADRs, and none of them ever executed:
  `sac agents twin` (every derived spec unloadable), the auth `screen` verdict
  (computed, persisted nowhere), `restart.policy` (no enforcer in ~93 specs),
  and `auto-merge-to-develop` (0 runs since 07-09). `_jobs_plugin.py`'s own
  docstring had already named the pathology — *"shipped but scheduled nowhere,
  it was an inert alarm"* — which is the point: we diagnosed it in a comment
  and kept doing it. A postmortem in a comment is not a countermeasure.

  The detector checks two half-pair forms deterministically and reports three
  states (`LIVE` / `INERT` / **`UNKNOWN`** — "I cannot tell" is never "inert",
  because a false INERT that gets a working feature deleted is worse than the
  disease):
  - a JobSpec declared but unreachable via the real `discover_jobs()` — which
    swallows a raising provider with a mere `logging.warning`, so ONE bad spec
    silently drops all four of sac's timers;
  - a declared `kind` no consumer can see, or a consumer filtering on a kind
    outside `ALLOWED_KINDS` (one that can never match anything, ever).

  It runs in `pytest-matrix-on-ubuntu-py{3.11,3.12,3.13}`, a required status
  check on `develop` and `main` — deliberately NOT in `quality-audit`, whose
  every step is `continue-on-error: true` and therefore could never go red. A
  checker nobody runs is just the fifth instance of the disease.

  NOT covered, stated plainly: declared-vs-**deployed** (whether a timer is
  actually installed and enabled on the fleet host) is unanswerable from CI —
  the suite runs in a SIF with no access to the host's `systemctl --user`, and
  answering it from the JobSpec *source* is the exact trap that produced a P0
  diagnosis off a 4-day-stale schedule. Out of scope beats answered wrongly.

### Fixed

- **The pre-stop rescue no longer pushes — it saves work LOCALLY and stops
  there** (`_pre_stop_rescue`, PR #743). The fleet-default autosave that runs
  on `sac agents stop` force-pushed worktrees it did not own, under the
  stopping agent's identity, with no test gate. Observed 2026-07-17: a stopping
  agent force-pushed a peer's `feat/` branch to the shared remote (bytes a peer
  never reviewed, published under a name that never saw them); separately, two
  `rescue:` commits reached `origin/develop`. Operator ruling 2026-07-17
  (「プッシュはなしじゃない？」): the rescue commits locally — in place on a
  topic branch, onto a `rescue/<agent>-<ts>` side-branch on a protected branch
  — and never pushes either. `push_branch()` is **deleted** (function + both
  call sites), so the ban is structural, not conventional: no code path is one
  edit away from publishing again. `workdir` is a host bind mount, so the local
  commit already survives the restart this module exists to make cheap — the
  push was never what made the work durable. Two regression guards
  (`test_rescue_never_pushes_*`) exercise the rescue against a REAL reachable
  origin and assert nothing lands on it, so a reintroduced push goes red — the
  observe-don't-assert acceptance test the earlier #578 lacked. NOT covered:
  why two rescue commits reached `origin/develop` on 2026-07-13 stays open
  (narrowed to a drift/propagation question, not a broken guard — the guard
  fires correctly in current code); removing the push kills the irreversible
  harm regardless of that answer.

- **Every `sac dev` job verb was inert, and had been for weeks.**
  `_dev_jobs.py` passed the CLI GROUP NAME straight through as the JobSpec
  KIND filter, so `sac dev systemd list` asked for `kind="systemd"` — a value
  `JobSpec.validate()` rejects at construction (`ALLOWED_KINDS` is
  `{service,timer,cron}` since scitex-dev #153). All four of sac's real timers
  are `kind="timer"`, so the command printed "No sac systemd-kind jobs." and
  exited 0, forever. `sac dev daemon` was deader still: it filtered a
  never-legal kind AND delegated to `scitex-dev ecosystem daemon`, which is
  not an `ecosystem` subcommand at all. The group is removed; a long-running
  job is `kind="service"`, installed via the `systemd` group.

  The group→kind mapping is now `GROUP_KINDS`, a module-level SSOT that
  mirrors scitex-dev's own selection (`_jobs_cron.py` takes `cron`;
  `_jobs_systemd.py` takes `timer` + `service`), and the audit IMPORTS it
  rather than restating it — a checker that asserts its own opinion of what
  production ought to do is itself a dangling declaration.
  (Card `sac-dev-systemd-group-queries-dead-kind-20260716`, found 2026-07-16
  by watching it fail in production, deferred with a workaround; `docs/
  worktree-gc.md` had been telling operators to route around the broken
  wrapper.)

- **The fixture that hid it.** `test__dev_jobs.py` installed a hand-rolled
  fake `scitex_dev.jobs` whose `_Job` dataclass defaulted to `kind="systemd"`
  — a shape no real JobSpec can have — so 13 tests asserted in green that
  `sac dev systemd list` shows `sac.accounts-refresh` while production showed
  nothing. Identical in kind to the twin suite's 29 green tests over a
  `spec.env` shape v3 validation rejects. The tests now drive the REAL
  `scitex_dev.jobs` with REAL `JobSpec` objects, and skip rather than invent a
  stand-in when the contract is absent.

## [0.21.22] - 2026-07-17

**The version number was itself the bug.** develop carried 21 merged PRs
(#704–#725) while `pyproject.toml` still read `0.21.21` — a number ALREADY
PUBLISHED on PyPI, with DIFFERENT CONTENT. So the installed package and the
source tree agreed on the STRING and disagreed on the CODE, and every
instrument built to catch exactly that — `pip show`, `sac --version`,
`scitex-dev ecosystem check-versions` — compared the two, found them equal,
and reported agreement. All of them were wrong. A stale install and a current
one were INDISTINGUISHABLE by any check we had, which is the operator's
complaint stated precisely: 「どれがどれだかわかりにくい」 — you cannot tell
which is which. The remedy is not a better checker, it is a spent number: bump
and release aggressively, because a version that has been published can never
mean anything else again.

Measured while cutting this release, and the reason it is urgent: the master
host's venv reported `0.21.21` from its `.dist-info` while its `site-packages`
had `_hostsync` but NO `_reconcile` (#724) and NO `_maintenance` (#722) — a
tree matching no released version at all. Verification is by SYMBOL, never by
version string.

### Added

- **`sac agents reconcile` — the enforcer of "should be running => is
  running" (#724).** sac could observe drift and name it, but nothing closed
  the loop: an agent that should have been up simply stayed down until a human
  noticed. The verb makes the declared fleet state authoritative, with budgets
  and alarms so a reconcile pass cannot stampede the fleet.
- **`sac worktree gc` — permanent worktree-sprawl GC + cap alarm (#722).**
  Agent worktrees accumulated without bound; the GC reclaims them and the cap
  alarm fires before sprawl becomes an outage.
- **`sac whoami` + launch-time `CLAUDE.md` orientation (#717).** An agent
  could not reliably answer WHO it was or WHERE it ran, so it guessed —
  and guessed wrong.
- **`sac host push-config` — master-SSOT generated peer client configs
  (ADR-0021) (#718)**, with **bearer tokens riding the same guarded one-way
  channel (#721)** rather than growing a second path to the same hosts.
- **Cross-host liveness — a remote agent is probed ON ITS HOST (#708),** with
  `sac agents attach` reaching a remote agent over ssh (#707), the master
  showing remote-dispatched agents as running-on-peer via live probe (#710),
  and a multihop probe with honest UNKNOWN + spec-derived account (#711).
  Absence of evidence is reported as UNKNOWN, never as DEAD.
- **`sac ci why` — extract the real CI failure cheaply (#714).** Inverts the
  price of diagnosis: the answer costs a command instead of a log crawl.
- **WEDGED verdict state (#715).** A screen instrument, so an auth-dead agent
  sitting in a healthy tmux session can never read ALIVE. A PID is not a pulse.
- **`startup_commands` rejects unguarded `rm -rf $VAR` (#713)** — a
  195-repo landmine, defused at config-validation time.
- **ADR-0020: cross-host (Spartan) agent placement + a2a runbook (#706).**
- **Scheduling for the `sac host sync` drift detector, routed to a SEEN
  scitex-todo card (#716)** — a detector nobody reads is not a detector. (The
  `sac host sync` verb below shipped in 0.21.21 but was left filed under
  *Unreleased* by that release; #716 adds its scheduler.)
- **`sac host sync` — the centre can finally say WHICH CODE runs on a peer, and
  drift stops being silent.** sac could already LAUNCH an agent on Spartan but had
  no way to control the code version there, and nothing announced the difference:
  Spartan's checkout sat FIVE RELEASES STALE (v0.21.14 while develop was v0.21.20),
  with no post-merge pull anywhere, and it was found *by hand*. Two more silent
  divergences surfaced the same day — an agent left a branch checked out in
  Spartan's sac tree (which doubles as the CI runner's audit workspace), so a
  `develop` run audited that branch while claiming to test develop; and `~/.scitex`
  there had been a symlink into an unrelated paper project for weeks.

  The verb ships in two halves, and **detection is the product**:

  - `sac host sync --check <peer>` / `--check --all` — READ-ONLY. Mutates nothing,
    exits non-zero on drift, so it works as a cron alarm rather than a report
    nobody reads. On its first live run it immediately found that `mba`'s fetch
    fails (its code state is genuinely UNKNOWN) and that `nas` runs sac as a plain
    wheel with no checkout to reconcile at all.
  - `sac host sync <peer>` / `--all` — the fast-forward-only remedy, behind loud
    preconditions.

  One-way by construction — code flows centre → remote and a remote never
  originates it:

  - **AHEAD is an ALARM, not a merge.** A peer holding commits the centre lacks has
    already broken the one-way property. sac will not merge them back (that would
    make the remote a source of truth) and will not discard them (that would destroy
    them). It prints them by subject line and REFUSES. A diverged remote is a bug
    report, not a branch to reconcile.
  - **Dirty trees are refused**, never stashed. **`--force` overrides the CI-idle
    guard only** — it buys no destructive git operation, so the verb is safe to run
    unattended.
  - **UNKNOWN is not clean.** An unreachable peer, a failed fetch, or an unreadable
    CI state all refuse; sac never mutates on an unobserved negative.
  - **CI guard:** refuses while the peer's runners are busy *or* a run is merely
    queued — an idle runner is one queued job away from busy, which is less time
    than a merge takes to land.
  - **Verification is by SYMBOL, never by version string** (those are proven liars —
    eleven tags shipped nothing while reporting success). After the fast-forward sac
    re-probes the peer and asserts HEAD is the sha it aimed at, that the interpreter
    LOADS sac from inside that very checkout (catching a wheel or fossil `.dist-info`
    shadowing an editable install), and that a real symbol imports out of it.

  Drift is measured from the git OBJECT GRAPH (`rev-list --count`), never mtimes: a
  plain `git pull` rewrites mtimes without changing content, and GPFS clock skew
  across hosts makes them meaningless. The remote checkout is located by asking the
  peer's own interpreter where it loads sac from — never by expanding a `~` locally,
  which yields the *centre's* home. Everything dispatches through `build_ssh_argv`,
  sac's single remote choke point, so ProxyJump chains and Lmod preambles apply for
  free. Credential distribution deliberately does NOT ride along yet; when it is
  decided it should use this same guarded one-way channel rather than growing a
  second path to the same hosts.

### Fixed

- **A remote tmux probe must not use a login shell (#709).** `ssh peer bash -lc
  "tmux has-session"` returned rc=1 and `open terminal failed: not a terminal`
  against a LIVE session — the login profile poisoned the exit code, so a
  healthy remote agent read DEAD. The probe now calls tmux directly.
- **A stale heartbeat must not outvote a live tmux-DEAD on one instrument
  (#705).** Two readings of the same syscall are one witness, not two.
- **`sac whoami` renders underivable facts as a placeholder shape, not the word
  UNKNOWN (#719)** — "UNKNOWN" is a value a field can legitimately hold, so it
  could not be distinguished from an answer.
- **The privileged group may spawn (#720)** — operator ruling; the strongest
  group was absent from the spawn allowlist.
- **Wedged threads are joined at teardown so a straggler decrement cannot cross
  into the next test (#723).** The escaped thread landed its decrement in an
  unrelated test, which then failed for reasons that were nowhere in its own
  code — a race that made CI a liar rather than a gate.

### Changed

- **`uv` is pinned at all six `setup-uv` call sites (#725).** Every one
  installed `latest`, so CI silently re-rolled its own toolchain on someone
  else's release schedule — a green run proved nothing about tomorrow's.
- **`scitex-todo` pinned to `0.13.5` in the base + scitex container defs
  (#704).**

## [0.21.21] - 2026-07-15

The release exists to carry **#696** to the machines. Everything else here is
what had to be true for it to actually arrive.

### Fixed

- **`sac image build` has been dead since #652, and the SIF is how sac reaches the
  fleet.** #652 added a custom hatchling build hook (`[tool.hatch.build.targets.*
  .hooks.custom] path = "src/hatch_build.py"`). `stage_build_context()` copies
  pyproject.toml, README.md and the package — but nothing taught it about the new
  file, and the wheel never bundled it either. hatchling resolves a hook path
  against *the tree being built*, and in a SIF build that tree is the staged one,
  so every `sac image build` died ~8 minutes into `%post`, inside apptainer, on a
  machine nobody was watching:

      OSError: Build script does not exist: src/hatch_build.py

  Staging now copies **every path pyproject NAMES**, and the wheel force-includes
  the hook into the inert `_bundled/` data dir (no `__init__.py` — bundled is not
  packaged, so hatch_build.py's own rule that an `import hatchling` module never
  reaches the runtime path still holds).

  The reason no test caught it is worth more than the fix: every staging test ran
  against a fixture whose pyproject **declared nothing**. A fixture that declares
  nothing cannot disagree with a stager that copies nothing — the suite was green
  and blind at the same time. The new guard stages the **real** package root and
  asserts the general invariant, derived from the staged pyproject rather than
  hardcoded: *every path pyproject declares must exist in the staged tree.* It
  fails for the next forgotten file too, not just this one. A second test pins that
  the pyproject actually declares a hook, so the guard can never pass vacuously.

### Changed

- `pythonpath = [".", "src"]` — the rootdir joins the test import path, so
  rootdir-relative imports (`tests.*`) resolve identically from any cwd. #698's
  `pytest_sessionstart` guard was re-verified in both directions afterwards: it
  still aborts when `scitex_agent_container` resolves outside `<rootdir>/src`.

### Shipped from develop (already merged, released here)

- **#696 — `may_destroy`'s two witnesses were the same syscall.** Read from inside a
  container — which is where every fleet agent runs — the shipped v0.21.20 reported
  every healthy peer as DEAD with `may_destroy=True`. Its two "independent"
  witnesses were the same `os.kill(pid, 0)` on the same pid, an identity the module
  documented in its own docstring. `Signal` now carries a closed-set `instrument`,
  `may_destroy` dedupes by instrument, and a cross-namespace pid read is UNKNOWN,
  not DEAD. A false-RED is worse than a false-green here: its remedy destroys a
  healthy agent.
- **#698** — a bare `pytest` tested the INSTALLED sac, not the worktree.
- **#699** — the git hooks were advertised and enforced by nothing; they run now.
- **#700** — `check-merge-conflict` was INERT outside a merge (exit 0 without
  reading a byte).
- **#694 / #697** — the last 9 workflows off GitHub-hosted runners, plus the guard
  that keeps them off.

## [0.21.20] - 2026-07-14

### Fixed

- **The PR gate and the release gate are now the SAME environment — eleven tags
  shipped nothing.** PyPI sat at 0.21.17 while v0.21.18, v0.21.19 and eight older
  tags were GHOSTS: the tag exists, PyPI serves nothing. The two gates disagreed
  *by configuration* — the PR gate ran `tests/` single-process on a hosted ubuntu
  box; the release gate ran `-n $(nproc) --dist load` under xdist, inside the SIF,
  on a persistent-`$HOME` Spartan node. A green PR predicted **nothing** about the
  release, and the PR gate was *structurally incapable* of catching what killed it:
  a single-process run cannot race with itself. `test` failed on the release
  runner, `build`/`publish`/`release` were skipped via `needs: test`, and nothing
  reached PyPI. Silently. For months. `pytest-matrix` now runs the **same
  `run-in-sif.sh`** on the **same `vars.CI_RUNS_ON`** runners as the release
  workflow — not an equivalent setup, the same bytes. Green PR ⇒ green release,
  by construction.

- **`claim_port()` lost a race and raised a raw driver traceback — the bug that
  ghosted v0.21.18/19.** The pinned-port branch was a TOCTOU: it `SELECT`ed for a
  clash, then `INSERT`ed, with nothing in between. A concurrent claimant landing
  in that window tripped `UNIQUE(port)` and the driver's `IntegrityError` escaped to
  the caller. *Which* error you got — the intended diagnosis or a driver
  traceback — was decided purely by thread timing, which is why the failure moved
  between releases and read as a flake. Reproduced deterministically (16 threads,
  the real engine, no mocks): 6 raw escapes, 9 clean errors. The claim is now a single
  atomic statement (`INSERT ... ON CONFLICT DO NOTHING` + read-back).

- **A lost port race is now resolved by ORIGIN, so a concurrent fleet relaunch
  survives it.** Atomicity alone was not enough — a caught-then-failed claim is
  still a *failed launch*. `resolve_a2a_port` overwrites its own input
  (`"auto"` → the int it claimed), which made two opposite states byte-identical:
  an **operator pin** (a foreign holder is a real misconfiguration → must raise)
  and a **port we auto-allocated** and merely re-claim across a restart (taken
  while we were down → a *fresh* port is correct; a dead agent is not). That lost
  provenance is why a routine `--force` restart of an ordinary auto-port agent was
  traversing the pinned-port code at all. The origin is now threaded through, so
  restarting many agents at once no longer fails politely.

- **A test could act on the operator's LIVE `sac listen` pidfile.**
  `_listen/_single_instance.default_lock_dir()` hard-coded `Path.home()` and
  ignored `SCITEX_AGENT_CONTAINER_RUNTIME_DIR`, so the harness's sandbox floor
  never reached it. Its docstring promised "tests pass an explicit `lock_dir`" — a
  promise enforced by nothing. On the self-hosted release runner (`$HOME` = the
  operator's real home) that directory holds the live control plane's pidfile;
  acting on it tears down the in-memory a2a broker and deafens every agent's inbox
  at once. It now honours the same variable `_session_state.DEFAULT_STATE_ROOT`
  reads (one runtime root, one override) and resolves per-call.

- **`DEFAULT_STATE_ROOT` leaked across tests inside one xdist worker.**
  `test__status_movement`'s `isolated_runtime` fixture reloaded `_session_state`
  with its own tmp dir and never reloaded it back, leaving a dangling root in the
  process global for every later test in that worker. A sibling assertion was
  reading a path belonging to a *different* test — and
  `test_state_dir_for_default_root_is_under_user_home` was asserting the operator's
  real home, i.e. asserting the very pollution the sandbox exists to prevent. Both
  fixed; the latter now exercises the resolution logic instead of the ambient value.

- The sac-state floor is per-xdist-worker (one project-relative floor is a
  host-global namespace shared by every worker in a leg), and `tests/results/` is
  gitignored.

### Changed

- **No GitHub-hosted runners in the test gate.** Per operator rule (2026-07-14):
  if Spartan misbehaves that is *ours* to fix, never a fallback to hosted. The
  `pytest-matrix` job name is deliberately unchanged — it is a required status
  check on both `develop` and `main`, and renaming it would leave every PR blocked
  with all checks passing. Nine other workflows still declare `ubuntu-latest` and
  are tracked separately.


### Added

- **`sac agents rename <old> <new>` — the rename you cannot do safely by hand.**
  An agent writes its own name into six places on disk *plus* the shared task
  board, and the one a human misses is silent. The worst is the board identity:
  `SCITEX_TODO_AGENT_ID` is how scitex-todo knows the agent, so changing it
  without migrating the cards **orphans every card that agent owns** — it can no
  longer see its own work, and nothing tells you. Measured on the live board
  before this verb existed: `scitex-todo` owned **158 cards** (84 of them scoped
  `agent:scitex-todo`); a hand rename would have stranded all of them.

  `rename` moves all seven together, or none:

  1. spec dir `agents/<name>/`
  2. the spec's own self-references — `metadata.labels.project` / `.purpose`,
     `spec.workdir`, the `--overlay` path, `SCITEX_AGENT_CONTAINER_STATE_DB`,
     `SCITEX_TODO_AGENT_ID`, and any identity-bearing bind
  3. overlay dir `containers/overlays/<name>/`
  4. runtime + state dir `runtime/<name>/` (bound at `/state/<name>`)
  5. registry entry `runtime/registry/<name>.json`
  6. `state.db` — 16 name columns + 2 path columns, in one transaction
  7. **task cards**, via scitex-todo's own `reassign_task`

  Properties: **preflight refuses a running agent** (physical evidence — a live
  pid, not a row that merely claims to be open — so a stale row cannot wedge a
  legitimate rename, and a wedged-but-alive agent cannot be renamed out from
  under itself); **atomic** — every step records its inverse and any failure,
  including a *partial* card migration, rolls the whole rename back; a
  postcondition step then proves nothing is left under the old name.
  `--dry-run` prints every location exactly and touches nothing; `-y`/`--yes` is
  **required** to apply and the verb never prompts, so it cannot hang under cron,
  CI, or an agent's non-tty shell.

  The spec is edited by **loading it and changing the known fields** (ruamel
  round-trip, so operator comments and key order survive), never by a regex over
  the YAML — and the rewrite re-parses its own output and refuses to write a spec
  whose semantic diff is anything other than the changes it planned.

  sac **calls** scitex-todo's `reassign_task`; it does not reimplement it. The
  board belongs to scitex-todo, and a forked copy of another package's store
  logic drifts into a worse version of it.

- `SCITEX_AGENT_CONTAINER_ROOT` — override the sac install root that the rename's
  seven locations all derive from. Resolved at call time.

## [0.21.19] — 2026-07-14

**v0.21.18 was a GHOST TAG** — its release run died on a2a port exhaustion caused
by tests that were not isolated from the real state DB. Nine tags in this repo's
history shipped nothing at all. This is the first release that **verifies its own
artifact**, so a ghost is now a RED release rather than a silent success.

### Fixed

- **No test may touch the real sac state (#681).** `agent_start` in a test claimed
  an a2a port in the *real* DB and never released it — `claim_port` consults only
  the database (never whether a port is bound) and `a2a_ports.name` is the primary
  key, so every distinct test-agent name burned another port. Within one run,
  across three concurrent matrix legs, the 1000-port range exhausted **mid-run**
  and killed the release. The guard is **function-scoped** — that is what does the
  work; a session-scoped one would share a single DB across ~10k tests and
  re-exhaust the range from the inside. A canary test pins the scope: unguarded it
  printed `assert 19007 == 19000` — 19007 because the operator's live fleet DB
  already held 7 rows.

### Added

- **The publish job VERIFIES ITS OWN ARTIFACT (#680).** A green `twine upload` is
  evidence the *call returned*, not that the *artifact exists*. Publish now queries
  the version-specific PyPI endpoint (never `/simple/` or `latest` — both are
  CDN-cached and will answer 200 for a version that is not there; measured: this
  repo's own chain read the previous version for ~34s after a successful publish),
  requires real uploaded files, retries for eventual consistency, and **fails the
  release otherwise**. An empty version fails as a *config fault*, explicitly not
  as a ghost — a false RED whose remedy is "do not ship" is worse than the bug it
  catches.

## [0.21.18] — 2026-07-14

### Fixed

- **`sac listen` was declared as a JobSpec that installs a SECOND supervisor (#672).**
  0.21.17 shipped a `sac.listen` `kind="service"` JobSpec. scitex-dev derives the
  unit name from the job name VERBATIM, so it materialises `sac.listen.service`
  (a DOT) beside the `sac-listen.service` (a HYPHEN) that has actually supervised
  the daemon since 2026-07-05 (`Restart=always`, `NRestarts=0`). systemd treats
  them as unrelated units, so `scitex-dev service ensure sac.listen` does not adopt
  the running supervisor — it installs a second one. Two units, both
  `Restart=always`, both binding 127.0.0.1:7878, fighting for the port forever —
  and **every listen restart destroys the in-memory Broker, deafening every
  agent's inbox at once**. The JobSpec is removed and a test now pins its absence.
  `scripts/systemd/README.md` had already warned that the two must not run
  together ("Pick ONE"); it merged anyway.

## [0.21.17] — 2026-07-14

### Added

- **`sac listen start` and `sac listen stop` — `listen` is a NOUN, so give it
  verbs.** `listen` is a command group like `agents` / `db` / `host`, but bare
  `sac listen` *booted a daemon*. Every other noun group in this CLI prints help
  when invoked bare; this one silently became a server on 7878 — so a typo or a
  stray tab-complete started one. That is the anti-pattern the scitex CLI
  convention names outright (§1: *"trailing noun, no action: **never**"*).

  The group already had `restart` and `status` (the latter easy to miss — it was
  absent from the help's example block). It now has the coherent set:

  ```bash
  sac listen start      # boot the daemon (the explicit form of bare `sac listen`)
  sac listen stop       # NEW — idempotent, like `systemctl stop`
  sac listen restart    # unchanged
  sac listen status     # unchanged, now discoverable in `-h`
  ```

  `start`, not `serve`: the §1d catalog reserves `start`/`stop`/`restart` for
  *daemonized* lifecycle (a background process with a pid) and gives `serve` to
  foreground, browser-facing surfaces under a `gui` group. This daemon writes a
  flock-backed pidfile that `stop`/`restart`/`status` all address by pid, and a
  systemd unit supervises it. `start` also keeps SSOT with `sac agents start`.

  Options work on the verb (`sac listen start --bind …`) or on the group
  (`sac listen --bind … start`); the verb wins.

  `stop` is `restart`'s stop half on its own — both now call one implementation
  (`_listen._stop.stop_listen`), so the two verbs cannot drift. It inherits the
  full self-heal: SIGTERM → grace → SIGKILL, verify-dead *before* clearing the
  pidfile, then force-kill a wedged remnant the pidfile never named (the "curl
  hangs forever" case). `--json` emits a machine-readable envelope.

### Deprecated

- **Bare `sac listen` (boot-by-default) — removal in v0.23.0.** It **still
  boots**, and deliberately so. Three launchers still invoke it bare:

  1. `scripts/systemd/sac-listen.service` — `ExecStart=/usr/bin/env sac listen`
  2. `_listen/_restart.py` — the respawn argv, `[sac_binary(), "listen"]`
  3. `_jobs_plugin.py` — the `sac.listen` systemd JobSpec (#543), `command="sac listen"`

  `sac listen` *is* the host control plane on 127.0.0.1:7878, and the whole fleet
  loses host access when it is down — flipping the bare form to show-help would
  take it offline. So this is phase W of the deprecation ladder: **warn and
  forward**, never break.

  Bare boot now prints a stderr warning naming `sac listen start` and the removal
  version. **Follow-up (required before v0.23.0):** move all three launchers to
  `sac listen start` — but only once a `sac` carrying the `start` verb is actually
  *deployed* everywhere, or a respawn/JobSpec would die on "No such command" and
  the control plane would never come back.
### Fixed

- **`a2a_send` reported SUCCESS for a message that reached nobody — agents were
  silently swallowing each other's messages.** Reported by the `grant` agent,
  who measured it live: of four peers that `a2a_peers` listed as running (pid,
  port, start time, group `active`), two delivered and two had
  `delivered_subscriber_count=0`. The tool *did* put "reached no live
  subscriber" in its response **body** — but returned it as a plain
  `list[TextContent]`, and the MCP low-level server stamps `isError=False` on
  anything a handler returns that way. So the protocol classified the call as
  successful. In grant's words: *"Had it returned a bare 200, I would have
  believed the message landed and moved on. How many agent-to-agent messages
  have been swallowed this way? Nobody would know."*

  A 0-subscriber send is now an **MCP error** (`isError=True`), so a caller
  cannot mistake it for delivery. It keeps the structured detail — target,
  machine-readable `code`, subscriber count — and adds what to do instead.
  Notably it does **not** tell you to re-send (sac persists to
  `channel_events` *before* it publishes, and replays undelivered rows on the
  target's next connect, so the message is queued, not lost — re-sending would
  double-deliver), and it does **not** tell you to restart the target
  (0 subscribers means a detached inbox adapter, not a dead agent).

- **`GET /agents` (and so `a2a_peers`) conflated REGISTERED with REACHABLE.**
  Every row said what the registry *declared* — a pid, a port, a group — and
  nothing said whether a message would actually wake anybody. That signal was
  load-bearing: the fleet constitution says to confirm a peer is "alive and
  able to act" before handing it work, and `a2a_peers` is the tool provided to
  do it. It answered yes for a deaf agent.

  Rows now carry `inbox_subscribers` (live SSE subscribers on that agent's
  inbox stream) and `inbox_reachable`, which is **ternary** on purpose:
  `reachable` / `unreachable` / `unknown` — the last for a peer on another host
  whose broker this listen cannot observe. "I could not check" is never
  rendered as either success or death. Same fields on
  `GET /agents/<name>/status` and in `sac agents health --json`.

  `healthy` is deliberately **not** derived from the subscriber count, and
  nothing auto-restarts on it. Measured during this investigation:
  `claude-code-telegrammer`'s zero was a *transient* reconnect window on a
  perfectly healthy agent — a restart would have destroyed a live session.

- **The account picker threw away ~10% of a 7-day Max-20x window, every cycle.**
  `sac accounts list` at the time of the report:

  ```
  alpha-example-com   5h 28%   7d 67%  (resets in 5d 14h)
  beta-example-com  5h  0%   7d 90%  (resets in 9h06m)
  work-example-com  5h  0%   7d 90%  (resets in 6 MINUTES)   <- 10% about to evaporate
  ```

  The picker sent every agent to `alpha` (67%), so `work-example-com`'s
  remaining **10% of a 7-day window was deleted unused six minutes later**
  (operator: 「毎回 90%で10%捨ててる」 — we bin it every cycle).

  Root cause: `_creds._quota_rank.pick_ranked` **had no notion of when a window
  resets.** It scored "90%, resets in 6 minutes" and "90%, resets in 6 days"
  *identically* and avoided both — but they are opposites. 90% with 6 days left
  is a genuine reserve (avoiding it is correct); 90% with 6 minutes left is
  **use-it-or-lose-it**, and avoiding it burns the capacity for nothing.

  The reset time was not merely unused — it was **unreachable**. The usage API
  returns `resets_at` for both windows and `_account.claude_usage` already parsed
  it, but `_account.quota_cache_refresh` **dropped it when writing the aggregate
  `quota-cache.json` the picker reads**, so the ranker was structurally unable to
  see it. (`sac accounts list` renders "resets in …" from a *different* cache —
  the per-account `usage.json` — which is why it was visible to the human and
  invisible to the picker.)

  Fixed in three parts:
  - `quota_cache_refresh` now persists `reset_at_5h` / `reset_at_7d` into the
    aggregate cache (additive; entries stay valid when upstream omits them).
  - `_quota_rank.is_expiring_7d` classifies a near-capped window whose reset is
    imminent as **expiring, not scarce**: it no longer suffers the `near_capped`
    demotion, and its rendezvous-hash weight is boosted so the fleet spends
    vanishing capacity before a reserve that persists.
  - `_pick_healthy` applies the same rule to the `preferred` account, so an agent
    is no longer rotated *off* the very account whose quota is about to evaporate.

  On the table above the expiring account goes from **0 of 60 agents to 37 of 60**,
  while the 9h-away reserve stays correctly avoided (**0 of 60**) and the fleet
  still spreads (23 of 60 to `alpha`).

  Bounded against a 429 (the risk of routing onto a 90% account): the 5h window
  remains the supreme, untouched gate; an account with <2% of its weekly window
  left is never treated as expiring capacity; the horizon is 2h, so worst-case
  "stuck at the cap" exposure is short; the preference is a spread *weight*, not
  a hard tier, so a bulk restart cannot stack the whole fleet onto a window with
  10% left; and a 429 at these usage levels already classifies as `Mode.ROTATE`
  (`_account.rate_limit_classifier`), which rotates the agent to a *different*
  healthy account — `rotate_account` excludes the current one, so it cannot
  thrash back onto the drained account.

  An old cache with no reset stamps degrades to exactly the previous behaviour.

- **Three CI legs shared ONE tmux socket — this is what failed the 0.21.16
  release (#667).** `SOCKET = "sac-probe-tests"` was a literal. A tmux socket is
  keyed by `(user, socket-NAME)`, **never by process**, so a literal name is a
  *host-global namespace*. The comment above it called the socket "private", and
  it was — private from the **operator's** fleet. Not from our own sibling CI
  legs:

  ```
  test (3.12)  runner=scitex-agent-container-03             23:24:23 -> 23:31:16  [ok]
  test (3.11)  runner=scitex-agent-container-02             23:24:23 -> 23:31:10  [ok]
  test (3.13)  runner=spartan-cpu-scitex-agent-container-01 23:24:23 -> 23:31:25  [FAIL]
  ```

  All three started **in the same second** and overlapped for seven minutes;
  `-01/-02/-03` are three runner *registrations of one physical node*, same user.
  So all three drove a **single** tmux server and killed each other's sessions.
  Note *which* two tests failed: the only two asserting an **exact global count**
  (`== {}` and `len == 30`). The four asserting *membership* structurally cannot
  see a collision. That asymmetry is the fingerprint.

  This is the **same dead invariant #662 already documented** in `exec-in-sif.sh`
  — "runs here are serialised (one job at a time)" stopped being true the day -02
  and -03 were registered. #662 removed *its own* dependence on it and nobody
  grepped for the rest. This was the rest.

  The socket name is now unique per process (pid + uuid), so concurrent legs and
  xdist workers cannot meet. The subprocess deadline went 10s → 30s: a fixed
  deadline tight enough to blow on a three-legs-at-once box is a race, and it
  raises inside the *fixture*, reporting as a broken test rather than a busy
  host. Measured, not assumed — old code, 2 concurrent legs: **FAILED**; new
  code, 3 concurrent legs: **6 passed, 6 passed, 6 passed**.

### Added

- **`sac listen` is now a supervised service (#543).** It is declared as a
  `kind="service"` JobSpec (`sac.listen`, `restart_policy="always"`) via the
  `scitex_dev.jobs` entry point, so `scitex-dev service ensure sac.listen`
  installs and keeps it alive (systemd `--user` where available, a respawn
  keep-alive otherwise). Until now **nothing restarted it**: the listen log
  showed two *clean* shutdowns followed by silence — it had no supervisor at
  all, and the fleet's control plane simply stayed down until a human noticed.

## [0.21.16] — 2026-07-14 *(tagged, never published — see 0.21.17)*

**⚠️ 0.21.16 WAS NEVER PUBLISHED EITHER.** Its release run died on the CI tmux
collision fixed above (#667) — `test (3.13)` failed, so `build`/`publish` never
ran and PyPI stayed on 0.21.14. The *code* below is sound and is included in
0.21.17. **Install 0.21.17.**

**⚠️ 0.21.15 WAS NEVER PUBLISHED — it is tagged, but nothing reached PyPI, and
that is deliberate.** It shipped #658 (the shared-executor fix) *with a hole*:
#658 did not introduce the cancellation race below, but it **widened the window
enormously**, so 0.21.15 would have traded a thread leak for a `sac listen` that
cannot be stopped. It was held back rather than published.

### Fixed

- **`sac listen` could ignore `stop` and `restart` entirely, and never shut down
  (#663).** On **Python 3.11 — the version the fleet runs** — `asyncio.wait_for`
  **silently swallows a cancellation** when the inner future resolves in the same
  instant:

  ```python
  except exceptions.CancelledError:
      if fut.done():
          return fut.result()      # the cancellation is dropped on the floor
  ```

  Every background loop is `while True: await run_blocking_or(...)`, so one
  swallowed cancel and **the loop ticks forever**: `task.cancel()` returns,
  `await task` never does, and the daemon does not die on SIGTERM. `agents stop`
  and `agents restart` leave it running; a "cancelled" task is still probing.
  3.12 rebuilt `wait_for` on `asyncio.timeouts` and has no such branch.

  Measured over 120 cancellations of a 20 Hz loop:

  | dispatch | 3.11.15 | 3.12.3 |
  |---|---|---|
  | `asyncio.wait_for` | **13 swallowed** | 0 |
  | bare `await` (the fix) | 0 | 0 |

  Fix: bare `await future` + a `loop.call_later` deadline. No `wait_for`, no
  swallow branch, on any version. (`asyncio.timeout()` would also work but is
  3.11+, and `requires-python` is `>=3.10`.) The regression test was confirmed to
  **fail against the old dispatch** — a test that has never failed proves nothing.

- **A live agent's registry row was buried 64 seconds after it started (#644).**
  A freshly booted agent has not written a heartbeat yet, and the reaper read
  *no heartbeat* as *dead* and ended its row — after which `agent_send` refused to
  deliver to a demonstrably live agent. Measured: `paper-scitex-clew` started
  18:21:20, row ended 18:22:24, agent alive with a real pid and a real port.
  **Absence of evidence is not evidence of death.** Liveness now yields UNKNOWN
  where it cannot measure, and only an *observed* absence may end a row.

- **Tests raced real servers against arbitrary 5-second deadlines (#661).** The
  loopback server wasn't dead — it was **slow** (`server.started` measured at
  7.49s, because the listen lifespan does a filesystem walk plus local-store upserts
  before reporting ready). The old wait also **swallowed the server's startup
  exception**, burned its ceiling, and then blamed a timeout — so a *crashed*
  server and a *slow* one produced the identical error. The idiom was copy-pasted
  into **eight** places. Replaced with a shared helper that polls the real ready
  state and distinguishes slow from dead. Verified under 14-way CPU
  oversubscription: 6 failed → 10 passed.

- **The CI leftover-reap could SIGTERM its own sibling matrix legs (#662).** The
  reap is legitimate (leaked `sac` processes hold a2a ports until the allocator
  starves), but it justified itself with *"runs here are serialised (one job at a
  time)"* — true when there was **one** runner, and silently false once `-02` and
  `-03` were registered onto the same node. Now scoped by **age**, so the word the
  comment always used — *leftover* — lives in the mechanism instead of in an
  assumption the world can quietly invalidate.

## [0.21.15] — 2026-07-14 *(tagged, never published — see 0.21.16)*

Honesty release. Every fix here is the same bug wearing a different face:
**something reported a state it had not observed.** The headline (#658) is
the one that had been doing real damage for weeks while looking like
"flaky CI".

### Fixed
- **The shared executor leaked threads until nothing could run (#658).**
  `_off_loop.run_blocking` dispatched via `loop.run_in_executor(None, …)`
  — the event loop's **shared default `ThreadPoolExecutor`**. A
  `concurrent.futures` future that is *already running* **cannot be
  cancelled**, so when the `wait_for` timed out the worker thread was
  never stopped: it kept running the wedged call forever, still holding
  its slot in the pool. Six background loops did this on every
  overrunning tick.
  The default pool is only `min(32, cpu_count + 4)` — **6–8 threads** on
  a small host — and `asyncio.to_thread` uses **that same pool**. So once
  enough slots were gone, *a task that needs a thread simply never runs*:
  a trivial `to_thread(lambda: "ok")` never executed. That is why
  `sac listen` answered `/health` in 0.18s while **every authenticated
  route hung** (the fast path never touches the executor), why brokered
  spawns stalled, and — on Python 3.11, which is what the fleet runs —
  why `sac listen` **could not shut down at all**: pool workers are
  non-daemon, `shutdown_default_executor()` has no timeout before 3.12,
  and loop close joined an orphaned thread forever.
  Fix: a dedicated **daemon** thread per call. An abandoned call now
  leaks exactly one thread (you cannot kill a running thread in Python)
  but **starves nothing**, and outside the pool it is never joined at
  shutdown. Adds an `abandoned_call_count()` gauge, because a silent leak
  is how this survived. `_off_loop.py` had **zero tests** — that is how it
  shipped; the new starvation tests were confirmed to *fail* against the
  old dispatch.
  This one defect had been misread for weeks as "CI is slow", "the
  runners are slow", and "cancelled means flaky". It also **ghosted the
  v0.21.14 release** (the tag pushed; PyPI got nothing).
- **`agent_send` declared every live peer "stopped" (#657).** In a
  container `$HOME` is `/home/agent`, so the peer lookup resolved a
  private, empty state DB and reported `not running` for agents that were
  answering messages at that moment. It now brokers to the host `sac
  listen` through the same door `agent_status` and `agent_spawn` already
  use. Bare-host behaviour unchanged. An unreachable broker, an ACL deny,
  or a 5xx now yields **UNKNOWN — never "stopped"**: failing to *ask*
  is not evidence of death.
- **`restart` reported a restart that never happened (#656).** The stop
  leg warned "previous runtime still running … proceeding to start
  anyway", walked into the duplicate-session collision it had just
  predicted, and printed success over the survivor. It now escalates
  SIGTERM → SIGKILL against the tmux **pane** pid (the launcher exits
  immediately; killing it would look like a fix and do nothing) and
  raises `StopEscalationError` rather than starting on top of a live
  process.
- **`listen` asserted a cause nobody measured (#656).** "the broker is
  unreachable; it may be flapping" was emitted on any transport timeout —
  while the daemon was up and serving. Both clients now probe the
  unauthenticated `/v1/health` **before** naming a cause, and say which
  case they actually observed. The word "flapping" appears nowhere in
  that path: nothing on it can see a crash loop, so nothing on it may
  claim one.
- **A tmux-green agent could hide a dead token (#646).** `sac agents
  list` now surfaces **auth-failed** as distinct from `running` — a live
  session wrapper is not evidence the Claude inside it can make an API
  call. `--all-running` reaches auth-failed agents for `stop` too, not
  just `restart`.
- **Tests read and wrote the live fleet registry (#641).** An isolation
  fixture set `$HOME`, but the DB path is a module-level constant
  computed at **import** time — an env override cannot redirect it. The
  fixture only *looked* like isolation while the tests hit the real
  registry. Both read-paths are now redirected.

### Added
- **`sac ports`** — read-only port-hygiene inventory. One command shows
  every port sac uses with live status: the `sac listen` control-plane
  port (default 7878, resolved from `listen.port`) with its pidfile, and
  every a2a sidecar port CLAIM read in ONE `port_allocator.list_claims()`
  query (the same one-shot API `sac agents list` uses). Liveness is a
  bounded TCP-connect probe (`--timeout`, default 0.3s, run
  concurrently) so the command can never hang. Flags **CONFLICT** (two
  owners on one port) and **ORPHAN** (a claim with nothing listening),
  and prints a reference map of the scitex/sac port-assignment scheme
  (7878 · a2a range · the 3129X GUI/dashboard block). `--json` emits a
  machine-readable envelope. Mutates nothing — no claim is created,
  released, or changed.

## [0.21.14] — 2026-07-13

Incident-response release. The headline fix (#642) closes a fleet-wide
outage in which **`sac agents restart` itself rotated the shared OAuth
token**, killing every other agent on that account. Note that the bug
(#630) and its fix (#642) both land in this cycle, so the rotating
pre-flight **was never published to PyPI** — only `develop` installs
carried it.

### Fixed
- **The auth pre-flight was ROTATING the shared token to "check" it**
  (#642) — the fleet's "Login expired" outage.
  `_restart_preflight.probe_credential_usable` verified a credential
  *by refreshing it*. The OAuth `refresh_token` is **single-use**, so the
  probe **consumed it and minted a new access token**, leaving every other
  agent pinned to that account holding the token that had just been
  replaced. They 401'd, and Claude Code renders a 401 as the misleading
  **"Login expired · Please run /login"** — while nothing had expired and
  quota sat at 14%. Because it ran on **every** restart (pre-stop,
  unconditionally) and in `agent_start`'s force branch, *restarting agents
  to fix them rotated the token again each time, killing the agents just
  restarted*. It called `refresh_account_credentials` directly, bypassing
  the `sac accounts refresh` CLI's `skipped; token still fresh (TTL >= 2h)`
  guard, so it refreshed even a token with seven hours of life left. Only
  two real callers of that mutating refresh exist; this was the sole
  **unguarded** one. Fix: never probe a fresh token — spend the single-use
  grant only near expiry, the same threshold the host timer uses.
  *A probe that consumes the thing it probes is not a probe.*
- **`sac agents restart` reported a FAILED restart as a SUCCESS** (#642).
  `tui_session`'s duplicate-session guard returns `True` after *refusing*
  to start (idempotent for a plain `start`, a lie for a `restart`), so
  `agent_start` reported success, `agent_restart` propagated it, and the
  CLI printed green `Agent '<name>' restarted` directly beneath
  `FAIL: duplicate session`. Restart now **forces** its start leg (so it
  actually replaces the process), the CLI stops discarding the result,
  cross-host trusts the *peer's own verdict* rather than `ssh exited 0`,
  and the duplicate-session guard no longer recommends the very command
  that just failed.
- **Launcher secrets left argv** (#638, P1 security): `apptainer --env K=V`
  puts values in argv, which is world-readable at `/proc/<pid>/cmdline`.
  Secret-shaped vars now travel via a `0600` `--env-file`.
- **`sac listen` crash-loop on port contention** (#640): hot-standby +
  failover with `flock` as the sole atomic bind arbiter, so a duplicate
  daemon stands by instead of `exit 1`-looping under `Restart=always`.
- **Heartbeat tick blew its 30s budget and was abandoned** (#647): the tick
  cost **three `tmux` spawns per agent**, run serially. Batched to one
  `tmux list-sessions` for the whole fleet — **132 spawns / 5.20s → 1 spawn
  / 0.041s (125x)**, measured on 44 real sessions. An abandoned tick also
  stacked zombie threads that starved the shared executor `agent_restart`
  and `host_exec` dispatch through, which is why listen answered
  `/v1/health` 200 while restarts timed out.
- **Tests littered the repo root** (#643): the apptainer test shim wrote
  `sys.argv[2]` on `build`, but production appends an optional
  `--fakeroot` before the SIF — so it created a 1-byte file *named*
  `--fakeroot`, which the project audit then correctly failed. Red-lined
  every PR in the repo.
- **The registry could never prove an agent alive** (#649): **0 of 1229
  instance rows had *ever* carried a pid** — none of the four
  `record_instance_start()` call sites passed one, and the parameter
  defaults to `None`. So `_live_agent_pids()` dropped every agent, and
  `agent_send` refused to reach agents that were demonstrably running
  (tmux up, a2a port `LISTEN`). Corroboration: **0 `crashed` and 0
  `stale-cleared`** exit reasons in the whole history — *both* dead-agent
  reapers skip a NULL pid, so **neither had ever fired**. Now records the
  runtime's own long-lived pid (TUI → the tmux **pane** pid, since the
  launcher exits immediately and recording *it* would store a corpse;
  SDK → the apptainer pid). Remote rows stay NULL deliberately: a peer's
  pid could collide with an unrelated local process, and a *wrong* pid is
  worse than an honest unknown.
- Per-agent directory overlay auto-provisioned (#633); TUI boot prompt
  submitted via literal paste + idle-gated Enter (#632).

### Added
- **`sac --version` now reports the identity of the code that is actually
  LOADED**, not a declared string (#652):
  `scitex-agent-container, version 0.21.14 (g1513a4da wheel 2026-07-13) from /path/to/loaded/package`.
  A version string lies in both directions — a stale wheel, an orphaned
  `.dist-info`, or an image baked months ago all report a version that
  outlived their code. This release exists *because* of such a bug, and
  `0.21.13` reported the same number before and after the fix. The commit
  is read from whichever source is authoritative for the install kind: a
  **live `.git` read** for a source/editable checkout (a stamp written at
  install time goes stale on the next commit), and a **build-time bake**
  for a wheel/SIF (where no `.git` exists). Costs **+1.22 ms**. The heavy
  checks live in a new **`sac provenance`** (`--json`, `--strict` exits 1)
  — which also detects the *shadowed-import* trap, where tests silently
  exercise the installed package instead of your working tree.
- **`sac agents stop --all-running / --all-registry / --all`** (#648) —
  `restart` had bulk selection and `stop` had none, so there was no way to
  stop the fleet during an incident. (`examples/07` had been *documenting*
  `--all` for months without it existing.) Flags, enumeration and
  mutual-exclusion rules are now **shared** between the two verbs, with a
  test asserting they cannot drift apart again.
- `sac agents list`: local-tz `Started`, resolved `Host`, perf fixes (#635).
- `sac accounts list`: readable JST `Since`, relative reset hints, corrected
  fleet 7d-capacity semantics (#636).
- `agent_spawn` / `agent_twin` surfaced to agents, self-serve spawn
  directive, and a fail-loud broker-unreachable error (#639).

## [0.21.13] — 2026-07-11

First PyPI release since 0.21.11. v0.21.12 is a ghost tag (like v0.21.10
before it): its self-hosted release pipeline failed on a since-fixed
audit finding and nothing was published; its content (explicit spec
fields, no hidden defaults) ships here. This release also carries the
2026-07-10/11 incident-response wave.

### Fixed
- **Account-pool outage root cause** (#610): the OAuth token-refresh
  endpoint moved (`console.anthropic.com` → `platform.claude.com`);
  every refresh 404'd and was misreported as "refresh token rejected".
  Correct URL + `$SAC_ANTHROPIC_OAUTH_TOKEN_URL` override, honest
  transport-vs-rejected failure classes, loud per-account refresh
  alarms on every timer run, self-diagnosing picker errors, and the
  credential bind flipped `:ro` → `:rw`.
- **Quota-aware account pick** (#611): avoid 5h-blocked and
  7d-near-capped accounts; load-balance the fleet per agent.
- **`sac accounts list` dedupe** (#614): usage bars own the
  percentages (now with compact reset hints); the table slims to
  Account | Status | Last Update; Email/Plan columns removed.

### Added
- **`sac accounts login <name>`** (#608): semi-automated `claude /login`
  re-auth — only the browser-authorize step stays human.
- **Host-field routing** (#609): `host: local` banned with migration
  hints; `${HOSTNAME}` load-time resolution; transparent remote
  dispatch for lifecycle verbs when `spec.host` names a registered
  peer; fail-loud on unknown hosts.
- **Heavy-job demotion guard** (#612, P1 incident closure): baseline
  hook blocking undemoted image builds/mksquashfs/mass compression
  with the corrected `nice -n 19 ionice -c 2 -n 7` education; builds
  self-demote by default (#605) and warn remote-first under load.
- **Twin spawning** (#613): context-inheriting fork of a running agent
  (CLI verb + MCP tool + skill + ADR) — ephemeral cleaners or
  persistent companions; twins write under their own name.
- **Deterministic CCT bot-token pool injection** (#615): agent start
  resolves the Telegram bot token from the pool into `$HOME/.env`
  (0600, never argv, never logged); loud error naming the pool source
  when a channel-requesting spec has no token. Root `.envrc` untracked
  from the public repo (`.envrc.example` ships instead).

### Changed
- **Release pipeline moved to GitHub-hosted runners** (#616): the
  Spartan self-hosted SIF pipeline was a fail-quiet dependency;
  publishing now uses standard PyPI OIDC trusted publishing
  (org-transfer publisher config fixed 2026-07-11).
- **Load-time advisories route through scitex-logging** (#607) for
  consistent fleet-wide warning/error color coding.

## [0.21.11] — 2026-06-09

PATCH release. Re-cut of v0.21.10's accounts-list redesign after the
v0.21.10 tag's release workflow failed on `test_audit_all_clean` (PR
#349 itself introduced 3 STX-TQ007 violations in the new
`test__account_list_render.py` plus a stale SK-301 SKILL.md WARN that
was still on develop). v0.21.10 exists as a "ghost" tag — no PyPI
artifact, no GitHub Release; operators install
`scitex-agent-container==0.21.11` for the accounts-list redesign
PLUS the cleanup that unblocks the release pipeline.

### Fixed
- **chore(repo): clean 17 pre-existing audit-all violators** (#348,
  unblocks #341/#344/release). Splits 7 STX-TQ007 violators in
  `tests/scitex_agent_container/config/test__loaders_model_chain.py`
  (12→29 tests, 1-assert each via shared Arrange+Act helper); 4
  STX-TQ002 (AAA-marker) violators in
  `tests/scitex_agent_container/_runners/test__session_inbox.py`;
  relocates `tests/scitex_agent_container/containers/
  test_apptainer_scitex_def_libxcb.py` to `tests/integration/` to
  satisfy PS-204 (orphan-test mirror rule) while preserving the
  libxcb / libgl1 / libglib2.0-0 regression guards; adds the
  required `## <N> Interfaces` H2 and Four Freedoms blockquote to
  `README.md` (PS-107 / PS-110); trims `SKILL.md` from 6181→6070
  bytes to clear SK-301 (74-byte margin under the 6144 budget);
  fixes the post-relocation `parents[2]` repo-root walker in the
  moved apptainer-def test; and splits 3 STX-TQ007 violators
  introduced by #349 in `test__account_list_render.py`. No
  behaviour change — only test shape and docs.

### Included from v0.21.10 (ghost tag — not on PyPI)
- **feat(accounts): `sac accounts list` window-reset display**
  (operator gripe via lead, 2026-06-09). See the v0.21.10 entry
  below for the full description. Headers, per-row reset hints,
  and rolling-window legend all ship in v0.21.11.

## [0.21.10] — 2026-06-09

### Changed
- **feat(accounts): `sac accounts list` window-reset display**
  (operator gripe via lead, 2026-06-09). Three operator-visible
  clarifications to the Stored-accounts table; no behaviour change
  in the JSON path (`sac accounts list --json` schema is stable):
  - Column header `As-of` renamed to `Last Update` — the operator
    could not parse the abbreviation.
  - 5h%/7d% cells now carry an inline reset hint computed from the
    Anthropic OAuth usage API's `resets_at` field (parsed by
    `_account.claude_usage` into `reset_at_5h` / `reset_at_7d`).
    Example shapes: `42% (→21:05)` for the 5-hour rolling window,
    `15% (→Thu 17h)` for the 7-day rolling window. Local-tz
    precedence chain unchanged
    (`SCITEX_AGENT_CONTAINER_TZ` > `TZ` > system local).
  - When the upstream API did NOT return reset timestamps (older
    caches / API outage) the CLI prints a one-line legend below
    the table — `5h = rolling 5-hour window; 7d = rolling 7-day
    window` — so the operator still knows the windows are rolling
    rather than calendar-day. Headers stay compact so the table
    fits a typical ~120-col terminal.

  Implementation lifted the pure formatting helpers out of
  `_account_list_render.py` into a sibling `_account_list_format.py`
  so neither module exceeds the 512-line per-file cap (the renderer
  re-exports the helpers so existing imports keep working).
  Two new fields on `AccountRow`: `reset_at_5h` / `reset_at_7d`
  (optional, default `None`). `build_stored_rows` propagates them
  from the per-account `usage.json` cache.

## [0.21.9] — 2026-06-01

### Fixed
- **fix(channel): suppress empty-content delivery acks at the sender**
  (#260, lead handoff). Killed the empty-ack ping-pong spam hitting
  every inbox (incl. lead's). New ``_channel_ack_filter`` +
  ``_channel_auto_ack`` modules; sender-side filter drops empty-
  content acks before the wire so the receiver never sees them.
  Rate-limit env knobs (``SAC_AUTO_ACK_RATE_MAX`` /
  ``SAC_AUTO_ACK_RATE_WINDOW_S``) gate spammy auto-ack loops.
- **fix(smoke): update deny-row assertions for task #27 two-row
  contract** (#281). v0.21.8's pypa-publish failed because the
  smoke test ``test_listen_denied_send_persists_exactly_one_
  channel_events_row`` pinned the pre-task-#27 single-row
  contract; task #27 (block/unblock approve-flow, landed in
  v0.21.8's contents) intentionally added a second row (the
  ``approval_prompt`` push). Smoke test updated to the new two-
  row contract + 5 new assertions on the prompt body (embeds
  both ``sac a2a unblock`` and ``sac a2a block``, does NOT leak
  the sender's body). No production code change; v0.21.8's
  feature set still ships here.

v0.21.9 = v0.21.8's full feature set (#278 + #279, task #27 ACL
approve-prompt flow) re-cut after #260 + #281 unblocked the
release pipeline. The v0.21.8 tag exists on GitHub but is a
"ghost" — no PyPI artifact and no GitHub Release; operators
install ``scitex-agent-container==0.21.9`` for the same feature
set + the empty-ack fix + the smoke-test contract update.

## [0.21.8] — 2026-06-01

### Added
- **feat(acl): block/unblock approve-prompt flow** (#278 + #279,
  operator-requested via lead — task #27). Cross-group denied
  sends now emit ONE receiver-facing prompt embedding BOTH
  ``sac a2a unblock <s> <t>`` and ``sac a2a block <s> <t>`` so
  the receiver picks the verb. Dedupe: repeats from the same
  (sender, target) pair while pending DO NOT re-prompt. UNBLOCK
  writes ``comms_grants`` + removes any ``comms_blocks`` + clears
  the pending row (sender's future messages pass; the original
  denied message is NOT replayed — sender resends). BLOCK writes
  ``comms_blocks`` (block precedence over grant) + clears the
  pending row (sender's future attempts silently dropped — no
  receiver push, no approve-prompt re-fire, sender still gets
  403). New CLI verbs ``sac a2a unblock`` and ``sac a2a block``;
  legacy ``sac a2a grant`` aliased to unblock. The push body
  intentionally does NOT leak the denied message content —
  receivers decide on identity, not on content. Intentionally
  drops the earlier-design TTL knob + latest-wins / replay
  machinery per the operator's "fragile spam-debounce" feedback.
- **feat(acl): in-container broker for the ACL decision CLI verbs**
  (#279, operator-greenlit Q5 / lead FUTURE item 4). Today an
  in-container ``sac a2a {unblock,block,grant}`` used to write the
  per-container state.db — silently ineffective against the host
  listen's ACL checks (which consult the HOST'S state.db, a
  different file). This PR adds three new host-listen routes
  (``POST /v1/acl/{unblock,block,grant}``) + a stdlib-only HTTP
  broker (``_state/_acl_broker_client.py``) that mirrors the
  SAC-from-SAC ``_spawn_client`` pattern from #261. The CLI
  detects in-SIF via ``_lifecycle._in_sif_broker.is_in_sif`` and
  routes accordingly: in-SIF → host listen HTTP, bare-host →
  local DB helpers directly. Receivers can run the verb from any
  context and the write lands on the right db.

## [0.21.7] — 2026-06-01

### Fixed
- **fix(build): pin `hatchling<1.28` to dodge twine
  Metadata-Version 2.5 rejection.** hatchling ≥1.28 emits
  ``Metadata-Version: 2.5`` which the pypa-publish action's bundled
  twine rejects with ``InvalidDistribution: '2.5' is not a valid
  metadata version`` (verified on the v0.21.6 release build,
  workflow run 26728715926 — pypi-publish failed; no artifact landed
  on PyPI and no GitHub Release was created). Hatchling 1.27 emits
  ``Metadata-Version: 2.4`` which twine accepts. Same code contents
  as the unpublished v0.21.6 (see ``[0.21.6]`` section below for the
  feature/fix list); re-evaluate the pin when
  ``pypa/gh-action-pypi-publish`` ships a newer twine.

## [0.21.6] — 2026-06-01

### Added
- **feat(agents): `sac agents forget <name>`** (#270, operator
  backlog #3). New local-only registry-reset recovery verb for the
  "agent is gone, only stale rows persist" case (SLURM-reclaimed
  node, crashed peer that came back fresh, etc.). Tombstones the
  ``instances`` row with ``exit_reason='operator-forget'`` and
  unregisters the ``comms_nodes`` pin. NO ssh, NO local process
  signal. Refuses to act on a live instance unless ``--force`` is
  passed. Idempotent: no rows = no-op exit 0.

### Fixed
- **fix(start): preserve apptainer stderr in SIF build failures**
  (#271, operator backlog #4 partial). Pre-fix shape:
  ``_build_sif_from_{uri,def}`` returned ``False`` on apptainer
  build failure, silently dropping the stderr — callers saw only a
  generic "Failed to start agent" upstream with no diagnostic.
  Now ``capture_output=True`` + raises ``RuntimeError`` with the
  apptainer stderr verbatim. Success path unchanged.
- **fix(tests): drop unused `time` / `typing.Iterator` imports**
  (#273, ruff F401 cleanup on develop).
- **fix(tests): replace `monkeypatch` with `subprocess_shim` in
  test__forget** (#274, PA-306 §3 no-mocks). The new ``forget``
  test used ``monkeypatch.setattr`` which the audit gate
  forbids; refactored to the project's standard no-mocks
  ``subprocess_shim`` fixture (real fake ssh on $PATH).
- **fix(tests): drop literal `# noqa` from comment in
  test__handlers.py** (#275, ruff invalid-directive warning
  cleanup).

### Docs
- **docs(readme): refresh to v0.21.5** (#272). Adds ``sac agents
  forget``, the SAC-from-SAC broker subsection, the
  ``sac-listen.service`` systemd unit install recipe, the
  ``sac dev {systemd,cron,daemon}`` group, and ``sac registry
  sync``. Timestamp bumped.

## [0.21.5] — 2026-06-01

### Added
- **feat(listen): single-instance flock guard for `sac listen`** (#266,
  operator task #26 sub (1)). A second `sac listen` while one already
  holds the port used to crash uvicorn with bare `EADDRINUSE` + a
  Python traceback — loud but with no diagnostic about which process
  held the port. New `_listen/_single_instance.py` (`acquire_listen_lock`,
  `release_listen_lock`, `ListenAlreadyRunningError`, `default_lock_dir`)
  takes a port-scoped flock at `<lock_dir>/listen-<port>.pid` BEFORE
  uvicorn binds, stamps the current PID in the file body, and on
  conflict fails loud with the holding PID and lock-file path so
  `kill <pid>` is actionable without `lsof` / `netstat`. The flock is
  kernel-released on process exit (even SIGKILL / OOM) so a crashed
  listen never permanently jams the port. Acquired before
  `_register_self_comms_node` / `_maybe_sync_on_start` so a duplicate
  launch never touches the federated registry.
- **feat(systemd): `sac-listen.service` hand-maintained user unit**
  (#268, operator task #26 sub (3)). New `scripts/systemd/sac-listen.
  service` (`Type=simple` + `Restart=on-failure` + `RestartSec=5s` +
  `StandardOutput=journal`). The companion flock guard (sub (1))
  ensures `Restart=on-failure` cannot double-bind. The README is
  split into "federated scheduled jobs" (`sac.accounts-refresh`
  pattern, materialised from `scitex_dev.jobs`) vs "hand-maintained
  long-running services" (`sac-listen.service` lives here) so a
  future operator does not move this into the federated path by
  mistake. Install: copy to `~/.config/systemd/user/`,
  `daemon-reload`, `enable --now`.

### Tests
- **test(channel): pin SSE auto-reconnect across listen restart**
  (#267, operator task #26 sub (2)). Three no-mocks regression tests
  in `tests/scitex_agent_container/_mcp/test_channel_reconnect.py`
  using a real asyncio TCP server pin the invariant that the
  in-container SSE consumer (`_mcp/channel.py::_consume_sse`)
  reconnects after the listen drops the stream mid-flight (operator-
  restart scenario), records ≥ 2 actual TCP connection attempts, and
  recovers when the server starts AFTER the consumer is already
  trying. The exponential-backoff loop (0.5s → 30s cap) was already
  implemented; this PR pins it against regression. A flake-guard
  using a held-socket port reservation replaces a brittle "start →
  stop → restart on same port" approach.

## [0.21.4] — 2026-06-01

### Added
- **feat(broker): SAC-from-SAC — in-SIF `agent_start` brokers to host
  `sac listen`** (#261, operator-mandated 2026-06-01). When an agent
  runs INSIDE an apptainer SIF, `sac agents start <child>` (and the
  `agent_start` API) auto-detects the in-SIF condition
  (`APPTAINER_CONTAINER` / `SINGULARITY_CONTAINER`) and POSTs the
  spawn RPC to the host-side `sac listen` instead of trying nested
  apptainer (which is unsupported on the target HPC shape). The host
  re-runs `check_spawn`, records the parent → child lineage edge, and
  shells the real `sac agent start` against the bare host's
  apptainer. New `_lifecycle/_in_sif_broker.py`
  (`is_in_sif`, `broker_start_to_host`, `maybe_broker_in_sif_spawn`,
  `InSifBrokerError`); injection seam `in_sif_opener` on
  `agent_start`. Reuses the existing `SAC_LISTEN_BASE_URL` /
  `SAC_LISTEN_BEARER` env injection from
  `runtimes/_apptainer_listen_env.listen_env_flags`. Fail-loud
  contract: missing base URL / transport / 4xx / 5xx / malformed
  body → `InSifBrokerError` with status + body preserved verbatim.
  Bare-host path unchanged. Also fixes a latent listen-side bug
  exposed by the live test: `_listen/_agent_exec.py::agents_start`
  used to shell `["sac", "agent", "start", name]` (singular, removed
  in F-CS13); switched to `["sac", "agents", "start", name]` with a
  regression test pinning the argv shape.
- **feat(jobs): federate `sac.accounts-refresh` into `scitex_dev.jobs`.**
  New provider `scitex_agent_container._jobs_plugin:provide_jobs`
  registered under the `scitex_dev.jobs` entry-point group surfaces a
  single systemd `JobSpec` (`sac.accounts-refresh`, every 2h,
  `OnBootSec=15min`, `TimeoutStartSec=120s`) running `sac accounts
  refresh --all --skip-active`. New `sac dev {cron,daemon,systemd}`
  subcommands (`list`/`install`/`uninstall`) surface sac's own `sac.*`
  jobs by delegating to scitex-dev's ecosystem aggregator; they degrade
  gracefully (upgrade hint, exit 3) when the installed scitex-dev
  predates `scitex_dev.jobs` (requires `scitex-dev>=0.16.0` in
  production). The provider import is lazy so entry-point metadata is
  install-time only.
- **feat(accounts): `sac accounts refresh --skip-active`.** With
  `--all`, excludes the stored account whose `email_address` matches the
  currently-active `~/.claude` login (`~/.claude.json`
  `oauthAccount.emailAddress`, case-insensitive) so the in-use
  refresh_token is never rotated out from under the live session. No
  active account resolvable → skips nothing and logs it. Behaviour is
  unchanged without the flag.

### Fixed
- **fix(creds): :rw bind the per-account snapshot directly — no
  boot-time copy** (#262, operator task #15). Root cause of the
  2026-06-01 fleet-wide silent 401 outage: agents pinned via
  `spec.claude.account` got a FROZEN BOOT-COPY of the saved account's
  snapshot under `<state_dir>/claude/.credentials.json`. The
  in-container Claude CLI's ~1h OAuth refresh wrote back to that
  per-agent copy — not the source snapshot. After ~8h drift, every
  SDK turn 401'd silently (the telegram bridge still marked inbound
  👀 but the agent could not complete a turn). Hit the hub and multiple
  project agents (revived only by restart). Fix:
  `runtimes/_apptainer_creds.resolve_cred_file` pinned branch now
  returns the snapshot path directly. The caller's existing `:rw`
  bind in `_apptainer_auth.auth_argv` lands on the snapshot — the
  in-container CLI's refresh writeback goes to the snapshot, which
  is now self-healing and never expires while any pinned agent keeps
  running. Same-account-pinned agents now share a single mount
  target; the Claude CLI's atomic refresh writeback (tmp+rename) is
  safe under concurrent refresh. Safety gates (`PinnedAccountError`
  on absent / missing-`expiresAt` / already-expired snapshot)
  preserved verbatim. Operators upgrading mid-deploy with a leftover
  `<state_dir>/claude/.credentials.json` are unaffected (resolver
  neither reads nor mutates the legacy dest; regression test in
  place).
- **fix(tests): satisfy STX-TQ002 AAA-marker rule on safety-gate
  raises tests** (#263). Follow-up cleanup of an audit-gate violation
  that slipped onto develop when #262 was auto-merged before
  pytest-matrix completed. Three safety-gate tests used a combined
  `# Act / Assert` comment; split into `# Act` + `# Assert —
  pytest.raises is the assertion` (matches the sibling
  `test__apptainer_creds.py` style). No production code change.

### Changed
- **refactor(account): extract `sac accounts refresh` into
  `cli_pkg/_account_refresh.py`** (registered onto the `account` group at
  import time, mirroring `_account_sync_live`) to keep `account_group.py`
  under the per-file line cap.
- **chore(systemd): retire the static `sac-accounts-refresh.{service,timer}`
  templates.** The unit files are now generated from the federated
  `JobSpec` via `sac dev systemd install` / `scitex-dev ecosystem systemd
  install`; `scripts/systemd/README.md` documents the new policy (the old
  templates were pinned to the superseded `--all`, every-4h cadence).
- **chore(tests): package-level `conftest.py` clears in-SIF env
  pollution.** Two autouse fixtures clear `APPTAINER_CONTAINER` /
  `SINGULARITY_CONTAINER` (would route every test through the new
  SAC-from-SAC broker) and `SCITEX_AGENT_CONTAINER_AGENT` / `SAC_AGENT`
  (leaks the running agent's identity into statusline tests).
  Side-effect: fixes 8 pre-existing in-SIF env failures that surfaced
  only when pytest runs inside an agent SIF.

## [0.21.3] — 2026-05-28

### Added
- **feat(comms): stage 1 — symmetric federated `comms_nodes`** (ADR-0014,
  #234). New `comms_nodes` table (globally-unique `name` → `(host, a2a_port)`
  routing tuple) added to `KNOWN_TABLES` so `sac db export/import` carries
  it. `resolve_node_host` falls through to `comms_nodes` after the
  `instances` lookup, so a node living on another host's listen (e.g.
  `lead` on `ywata-note-win`) resolves correctly from a peer host.
  Symmetric ssh-pull anti-entropy via new `sac registry sync
  [--from PEER | --to PEER | --all] [--dry-run]` reusing the existing
  `sac db export/import` primitive over the operator's `peers:` ssh
  trust. Listen-startup hook registers the host's operator identity
  (from `LeadConfig`) into local `comms_nodes`; agent-lifecycle hook
  writes/tombstones the agent's row alongside the `instances` row.
  Conflict policy: name globally unique, fail-loud (`CommsNodeConflictError`)
  on `(host, a2a_port)` mismatch between sources. Adds `sac db export
  --tables TABLE[,TABLE...]` filter.
- **feat(comms): stage 2 — cross-host push via ssh-transport selector +
  ACL e2e** (ADR-0015, #236). `_node_channel._forward_to_remote` now
  selects per-host: ssh-curl when `target_host` is a member of
  `host_config.peers` (including `spartan-*` glob), HTTP otherwise.
  Generalized `_network._ssh_curl._post_via_ssh_curl(host, port, path,
  body, bearer, timeout_s)` helper shared by `/v1/turn` and
  `/agents/<name>/message:send` — same argv shape, ControlMaster reuse,
  body via ssh-stdin into `curl -d @-`. Receiver-side ACL already
  correct (admin-bearer path → `metadata.from_agent` honoured →
  `has_grant` checked against the **receiver's** local `comms_grants`).
  Closes the structural WAN gap that blocked Spartan-agent → lead push.
  No-mocks ssh-shim fixture (`tests/.../_helpers/ssh_http_shim.py`)
  installs a real `ssh` binary on `$PATH` that performs an in-process
  `httpx.post` against the destination loopback listen — substitutes
  the ssh tunnel without mocking subprocess. Stage 2 added 17 NM+TQ-
  compliant tests (5 happy-path e2e + 12 error-path); codecov on the
  diff landed at 87.50%.

### Fixed
- **docs(changelog): drop orphan `>>>>>>> origin/develop` merge marker**
  that survived a prior develop→main resolution and rendered as raw
  conflict text inside the v0.21.1 entry.

## [0.21.2] — 2026-05-28

### Added
- **feat(apptainer): `spec.apptainer.tmpfs_size`** (default `2G`) — relocate
  the container `/tmp` + `/var/tmp` onto the host filesystem via `--workdir`,
  so a `--containall` agent isn't capped at the 64 MB session tmpfs mid-run.
  Fails loud (`TmpfsSpaceError`) below the requested size; no-op when `""`
  or when the operator already passes `--workdir`. (#187)
- **feat(fleet): `sac fleet sync`** — cross-host `spec.yaml` + `to_home/**`
  audit across every peer in `config.yaml`, fail-loud on any divergence
  (no auto-merge). Worker `--collect`, `--peer`, `--only`,
  `--allow-unresolvable`, JSON output. (#207)
- **feat(acl): Phase-3 server-managed ACL enforcement** (ADR-0010) —
  per-spec `spec.comms` (outbound/inbound siblings/parent allow|deny,
  `a2a.listen`) and `spec.lineage` (`group`, `may_spawn`), persisted to
  `state.db` and enforced at the listen send path and the spawn gate. (#206)
- **docs(readme): Models section** + spec-reference "Available models"
  (opus/sonnet/haiku aliases → current 4.x families, `[1m]` context, full
  versioned IDs, provider override); skills `spec.claude` field table
  (account + provider); ADR-0012; refreshed CLI surface (fleet/host/accounts).
- **feat(base-image): apt-based fd/rg/bat/eza** with Debian symlinks. (#205)

### Fixed
- **fix(mcp): account tools call renamed `accounts` subcommands** — the MCP
  `account_show` / `quota_watch` tools invoked the removed `account` /
  `quota watch` CLI verbs; repointed at `accounts status` /
  `accounts watch-quota`. (#231)
- **docs(skills): purge v2-era field references from `_skills/scitex-agent-container/`** —
  brought seven skills in lockstep with the v3 validator (`config/_validation.py`),
  which strictly rejects `spec.remote`, `metadata.name`, top-level
  `spec.model`, `spec.skills`, and `dot_claude`. Highlights: full rewrite
  of `11_remote-deploy.md` to `spec.host` / `spec.hosts` + `sac --on <peer>`
  dispatch; YAML example in `01_config-v3.md` no longer ships
  `spec.skills` / top-level `spec.model` / `multiplexer-alive`; A2A
  AgentCard mapping in `07_a2a-protocol-extension-fields.md` points at
  the dir-as-SSoT name source and the file-based skill layout;
  `19_full-agent-troubleshooting.md` replaces the `spec.skills.required` /
  `spec.skills.available` table with the `to_home/.claude/skills/<id>/`
  delivery mechanism. Added validator tests covering the unknown-spec-field
  catch-all and the `metadata.name` / `dot_claude` / `spec.skills`
  rejection messages; relocation-vs-unknown messages stay distinct.

## [0.21.1] — 2026-05-26

### Added
- **feat(ssh): connection multiplexing across all sac→peer ssh calls**
  — every sac call that shells out to ssh now prepends
  `-o ControlMaster=auto -o ControlPersist=60s -o ControlPath=<dir>/%C`
  so concurrent calls against the same peer share one TCP+SSH master.
  Fixes (a) "control socket dir is read-only" inside apptainer SIFs
  where the default `~/.ssh/sockets` ControlPath lands on the overlay,
  and (b) silent drops when fanning out across hosts that cap
  per-user concurrent sessions (Spartan `MaxSessions`,
  sshd `MaxStartups`). The ControlPath dir defaults to
  `${TMPDIR:-/tmp}/.sac-ssh-cm` (writable inside apptainer); override
  with `$SAC_SSH_CONTROL_DIR`; opt out entirely with
  `SAC_SSH_CONTROL_MASTER=0`. New helpers
  `scitex_agent_container._state.host_config.ssh_control_options()`
  and `ssh_control_options_str()`, applied centrally in `build_ssh_argv`
  and at three direct-ssh call sites (`_network.peer._post_turn_via_ssh`,
  `cli_pkg.priority_cmds._ssh_start_agent`,
  `cli_pkg._send_preflight.default_ssh_runner`). New CLI
  `sac host ssh-opts` prints the flags shell-quoted for use in agent
  prompts as `ssh $(sac host ssh-opts) host cmd`. See
  `_skills/scitex-agent-container/11_remote-deploy.md` §
  "SSH connection multiplexing". Failure mode is fall-through: if the
  control dir can't be created (read-only mount, ENOSPC) the helper
  returns `[]` and ssh argv stays byte-identical to pre-patch.

## [0.21.0] — 2026-05-25

### Added
- **feat(provider): vendor-agnostic Anthropic-SDK backend override (PR #208)** —
  `spec.claude.provider` with `base_url` + `auth_token_env` points a sac
  agent's Claude-SDK session at any Anthropic-SDK-compatible endpoint
  (DeepSeek first). Host-side `runtimes/_apptainer_provider.py` emits
  `ANTHROPIC_BASE_URL` + `SAC_ANTHROPIC_API_KEY` + `CLAUDE_CONFIG_DIR`
  at start; auth resolution via `scitex_config` cascade
  (shell-export > `$HOME/.env` > default → fail-loud
  `ProviderEnvError`). `claude-*` model alias check is relaxed under a
  provider override; `provider` + `spec.claude.account` are mutually
  exclusive. New: `config/_provider_types.ProviderSpec`,
  `runtimes/_apptainer_provider.py`, `runtimes/_apptainer_auth.py`,
  ADR-0011, `examples/agents/deepseek-agent/spec.yaml`. 73 targeted
  tests; full pytest matrix green.
- **chore(audit): exempt sac from §6 MCP-Python parity (PR #209)** —
  adds `[tool.scitex_dev] mcp_parity_exempt = true` to pyproject for
  the audit-cli §6 check. sac's MCP tools mirror CLI subcommands, not
  top-level Python APIs (4 orphan tools: `agent_spawn`,
  `list_python_apis`, `quota_watch`, `subagent_get_state`). Closes the
  only develop-shared audit-conformance violation;
  `tests/develop/test_audit.py::test_audit_all_clean` now green on
  develop.

### Added
- **feat(account): credential auto-sync substrate (`sac accounts
  sync-live` / `watch-live`)** — keep the per-account store fresh the
  moment the operator runs `claude /login`, with zero manual `sac
  accounts save`. `sync-live` reads the live `~/.claude/.credentials.json`
  + the active email from `~/.claude.json`, derives the store-name
  (email slugified, e.g. `work@example.com` → `work-example-com`),
  and atomically snapshots the live cred in when the matching store is
  absent / older / expired (idempotent no-op otherwise). `watch-live`
  is the always-on daemon: watches the live credential (inotify via
  `inotifywait` when available, else a poll loop) and runs the engine on
  every change, logging each sync to stderr or
  `~/.scitex/agent-container/runtime/logs/creds-watch.log`. New
  `_account/creds_sync.py` (engine) + `_account/creds_watch.py`
  (watcher).
- **feat(account): `sac accounts list` credential-freshness column** —
  every stored account now shows `VALID (+Xh)` / `EXPIRED (-Xh)` /
  `ABSENT` read OFFLINE from the snapshot's `expiresAt`, so rotted
  stores are visible at a glance. The `--json` output gains `freshness`
  and `freshness_hours` fields. New `_account/creds_sync.account_freshness`.

### Fixed
- **fix(account): pinned-account credential resolution now fails loud**
  — when `spec.claude.account` names a store that is ABSENT or its
  credential is EXPIRED, `sac agents start` now aborts with
  `PinnedAccountError` carrying the exact remedy (`claude /login` to
  that account + `sac accounts sync-live`). Previously it silently fell
  back to the host live file (a *different* account) or launched with a
  stale token — handing the agent the wrong identity. A pinned agent
  must never silently fall back. (`runtimes/_apptainer_creds.py`)

## [0.20.0] — 2026-05-24

### Added
- **feat(account): per-agent OAuth account assignment
  (`spec.claude.account`)** — pin an agent to a specific saved
  Anthropic account (from `sac account list`). Multi-account
  load-balance enabler: agents on distinct accounts no longer collide
  on one server-side rate limit. Frozen boot-copy mechanism — the
  apptainer runtime copies the named account's `.credentials.json`
  snapshot into the agent's own state dir at start and binds the copy
  RW, so two agents on two accounts never fight one mount and a host
  `/login` never moves a pinned agent. Takes effect on next
  start/restart; `account=""` (default) keeps the host live-file
  behaviour. New `runtimes/_apptainer_creds.resolve_cred_file`;
  load-time soft-WARN when the named snapshot is absent (never fails).
- **feat(account): `sac account list` plan/tier + usage columns** —
  OFFLINE plan label (Pro / Max 5x / Max 20x) and rate-limit tier for
  every stored account, read from the snapshot's whitelisted fields;
  CACHE-ONLY usage (`—` until a per-account usage cache exists). New
  `_state/account_store.read_account_plan` /
  `read_account_usage_cache`.
- **feat(status): pinned-account display** —
  `resolve_agent_account_label(assigned_account=)` so a pinned agent
  shows `<name> (<email>)` in `agent list` / `agent status` regardless
  of the host's current `/login`.

### Fixed
- **fix(spec): migrate bundled `sdk-test` spec off removed v3
  top-level fields** (`runtime: docker→apptainer`; `image`/`model`
  under their engine blocks; dropped `dockerfile`).

### Changed (BREAKING)
- **refactor(api): drop ``reply`` field; ``text`` is the single canonical
  field** — the A2A sidecar's ``POST /v1/turn`` response now returns
  ``{"text", "session_id", "exit_after", "metadata"}`` only; the
  back-compat ``reply`` alias (introduced alongside the bounded-timeout
  fix in 63deaee) is removed. Affects all consumers:
  - ``sac peer post-turn --json`` now emits ``{"text", "exit_after"}``
    (was ``{"reply", "exit_after"}``). Pipe consumers using
    ``jq -r .reply`` must update to ``jq -r .text``.
  - ``sac listen``'s live-runner forward response carries ``text``
    instead of ``reply``.
  - ``a2a_proxy`` runner's non-JSON upstream fallback wraps the
    upstream body under ``text`` instead of ``reply``.
  - The Python ``_network.peer.post_turn_to_url`` parses ``payload["text"]``
    explicitly; a missing key now raises ``PeerError`` (no silent
    ``.get`` fallback). Callers must adapt.

### Added
- **feat(mcp): expose `agent_send` tool** — the MCP server now ships
  37 tools (up from 36); the new `agent_send` lets a lead drive
  another agent via a prompt instead of shelling out to `sac agents
  send`. Returns a structured `{status, response_text,
  response_metadata}` dict (status one of `"ok"`, `"error"`,
  `"timeout"`); cross-host agents route through the same ssh+curl
  control plane the CLI uses. Library-facing helper lives at
  `cli_pkg/_send.py::send_to_agent` so the HTTP / ssh logic isn't
  duplicated.
- **feat(apptainer): declarative overlay auto-create via
  `spec.apptainer.overlay_size`** — operators no longer have to run
  `apptainer overlay create --size N proj-<peer>.overlay.img` by hand
  for every new peer. Set `spec.apptainer.overlay_size: "5G"` (units
  M/MB/G/GB) alongside `spec.apptainer.overlay: <path>` and sac
  creates the overlay image on first launch if it's missing. Gated by
  the new `overlay_create_if_missing` flag (default `true`); set to
  `false` to keep "operator must pre-create" semantics. When
  `overlay_size` is empty AND the overlay is missing, sac now fails
  earlier with a clear `FileNotFoundError` ("set
  `spec.apptainer.overlay_size` for auto-create, or pre-create with
  `apptainer overlay create`") instead of letting apptainer error out
  cryptically at exec time. Behaviour for specs with existing overlay
  files is unchanged. See `docs/isolation.md` §7.

### Changed
- **docs/spec-reference.md** — verified field-by-field against
  `config/_parsers/` + `config/_validation.py`; corrected
  `spec.runtime` (REQUIRED → optional with default), `spec.dot_claude`
  (no auto-discover), `spec.startup_commands[]` (list of dicts not
  strings), `spec.listen` (LIST of port-declarations, not host-listen
  override), `spec.telegram.*` (field names: `bot_token_env` /
  `allowed_users` / `auto_connect` / `greeting`, not `enabled` /
  `chat_id`), and apptainer `image` (REQUIRED → optional). Flagged
  `spec.apptainer.relaxed` / `fakeroot` as `(DESIGN — not yet
  implemented in parser)` and noted that `spec.multiplexer` /
  `spec.env-file` are parsed but currently missing from
  `_KNOWN_SPEC_KEYS` (parser/validator drift to fix in a follow-up).
  Companion audit at `docs/spec-reference.audit.md`.

### Removed
- **docs/agent-spec-schema.yaml** moved to
  `docs/legacy/agent-spec-schema-cld-v1.yaml`. It documented the
  pre-v3 `cld-agent/v1` schema (`metadata.name`, `runtime: claude-code
  | slurm | slurm-tenant`, `container:` block, an external-hub block) which
  is now rejected at load time. Kept under `docs/legacy/` for
  historical reference only.

### Added
- **telegram fold (Phase 2 + Phase 3)** — the Telegram fold is now a
  first-class sac feature. `TelegramBridge` is fully ported from the
  upstream fleet bridge
  (`_telegram/_bridge.py`): aiohttp long-poll against the Telegram Bot
  API, `allowed_users` filter enforced on inbound updates (empty list
  fails closed), and graceful shutdown that closes the API session and
  releases the singleton lock. The per-bot-token `flock`
  (`_telegram/_lock.py`) lives at
  `~/.scitex/agent-container/runtime/telegram/<token-hash>.lock` and
  reclaims the lock when the recorded PID is dead — the failure mode
  that the standalone telegrammer hits and that previously required a
  manual `rm`. The bridge boots from `_mcp/server.py` via
  `_maybe_boot_telegram_bridge`, which only fires when
  `LEAD_TELEGRAM_AUTH_TOKEN` is set in the env (i.e. only on the lead
  session — subagents inherit a sanitised env and get a structured
  `{"error": ...}` response from the tools). The six transport tools
  (`telegram_send`, `telegram_reply`, `telegram_react`,
  `telegram_edit_message`, `telegram_download_attachment`,
  `telegram_send_document`) are wired to the in-process bridge and
  registered by default — opt out via
  `SCITEX_AGENT_CONTAINER_TELEGRAM_FOLD=0` (previously opt-in via
  `=1`). New `sac.telegram` Python API submodule re-exports the verbs
  for §6 parity. Inbound messages emit `notifications/claude/channel`
  payloads shaped `{"content": ..., "meta": {"source": "telegram",
  "chat_id": ..., "message_id": ..., "user_id": ..., "username": ...,
  ...}}`; these only render when the Claude Code launcher is invoked
  with `--dangerously-load-development-channels
  server:scitex-agent-container` — see `docs/design/telegram-fold.md`
  for the launcher dependency note + WARN-log signal.
- **telegram fold (Phase 1)** — design + scaffolding for folding
  claude-code-telegrammer's transport tools into sac MCP (Option A from
  `GITIGNORED/dev/05_sac-mcp-telegram.md`). New `_telegram/` package with a
  `TelegramBridge` skeleton (Phase 2 port target documented in the module
  docstring) and `_mcp/_tools/_telegram.py` with 6 transport tool stubs
  (`telegram_send`, `telegram_reply`, `telegram_react`,
  `telegram_edit_message`, `telegram_download_attachment`,
  `telegram_send_document`). Registration is feature-flagged off behind
  `SCITEX_AGENT_CONTAINER_TELEGRAM_FOLD=1` — no user-visible behaviour
  change yet. Design doc at `docs/design/telegram-fold.md`.
- **F-CS15** — `sac mcp` server. New `_mcp/` package + `cli_pkg/mcp_cmds.py`
  Click group exposing `start`, `doctor`, `list-tools`, `install` against a
  FastMCP server with 36 `sac_*` tools mirroring the CLI surface (agent /
  db / host / image / template / account / skills / introspection). Install
  with `pip install scitex-agent-container[mcp]`.
- **F-CS3** phase 2 — runner-side autonomous loop: SDK runner consumes
  `spec.autonomous` and drives turns until `drive_until` matches or
  `max_turns` is reached. New `_runners/claude_session._autonomous_loop`
  coroutine + `--autonomous-*` CLI args; container.py forwards the spec.
- **OAuth credentials synthesis** — `provision_anthropic_auth` writes a
  minimal `~/.claude/.credentials.json` when given a `sk-ant-oat-*`
  access token via `SAC_ANTHROPIC_API_KEY`, so Pro/Max plans work in
  containers without the host file.

### Changed
- **F-CS17** stage 3a–3d — CLI/TUI runtime, SLURM runtime, action/context
  pane abstractions, and the legacy Dockerfile all removed. `sac` is now
  container-only: docker / podman / apptainer engines, the SDK-persistent
  base image, and the standalone Python runner under `_runners/`.
- **Auth handoff renamed** to `SAC_ANTHROPIC_API_KEY`. The previous
  `SCITEX_AGENT_CONTAINER_CI_ANTHROPIC_API_KEY[_OAUTH]` envs are gone.
  `provision_anthropic_auth` only honours `ANTHROPIC_API_KEY` when set
  explicitly by the operator; otherwise it bridges (api-key form) or
  synthesises a credentials file (oat- form) from `SAC_ANTHROPIC_API_KEY`.
- **Container daemon argv** — drops `--rm`; lifecycle.stop now does an
  explicit `docker rm -f` after stop. Adds `--env HOME=/tmp` so the
  bundled `claude` binary has a writable home even when the host UID
  has no `/etc/passwd` entry inside the image. Forwards
  `SAC_ANTHROPIC_API_KEY` (and `ANTHROPIC_API_KEY` when explicit).
- **F-CS16** — schema flatten (`spec.image`, `spec.dockerfile` top-level),
  auto-build at start, validator hard-errors on legacy runtimes.

### Removed
- F-CS17: `runtimes/slurm{,_tenant,sbatch_spartan}.py`, the entire CLI/TUI
  stack (`context_manager`, `actions/{compact,nonce_probe}`, `auto/response`,
  `cli_pkg/action_cmds`), the legacy `containers/Dockerfile`, and all
  associated tests (~7,500 LOC).

## [0.13.0] — pre-rewrite snapshot

Reference tag for the state immediately before F-CS17. See `git log v0.13.0`
for the prior history.
