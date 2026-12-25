# Provider credential and account files

`sac accounts list` treats the provider as part of account identity. For
example, `claude-code:person-example-com` and
`openai:person-example-com` are distinct accounts even when their email-derived
slugs match.

## One page on all accounts

`sac accounts render-usage-page --out usage.html` writes what is left on every
stored Claude and Codex account, which paid API keys work and which models
answered in the last 7 days. `--json` prints the same data. Logins are read,
never renewed.

One time axis for all accounts shows the days until 32 days ahead:

| Mark | Meaning |
|---|---|
| light strip with an arrow | the plan runs, or its state is not known |
| red cross with a date | the plan is cancelled and ends there |
| circle, later ones faint | the weekly limit is reset |
| red piece | no quota, now or at the present speed |

Codex says whether a plan was cancelled. Claude says only that it is active, so
a cancelled Claude plan still has an arrow; the tooltip says so. Exact times are
in the tooltips.

```bash
sac accounts render-usage-page --out usage.html --lang ja --timezone Asia/Tokyo \
  --label person-example-com=person \
  --ledger payments.csv --ledger-category AI --ledger-column amount=amount_eur
```

- `--mark 2026-01-05T09:00+09:00=Audit` draws a line through all accounts. The
  time needs its zone. Repeatable.
- `--label NAME=TEXT` shortens the name of an account, host or payee.
- Conversations are read from your home and from the agents under
  `scratch_root` of sac's `config.yaml`; `--home GLOB` names other homes.
- The ledger needs the columns `date` (starts with YYYY-MM), `amount` and
  `payee`, or `--ledger-column` for other names. The last three months with a
  payment are shown.
- A vendor that does not answer keeps its last value, shown with its time.
- Extra credit and gift credit also keep their last known value when an answer
  comes without them, for example from the usage cache of an older sac.
- The cache is `usage-page/` in sac's runtime folder. Delete it at any time; the
  next run then reads a week of conversations again, which can take minutes.

## OpenAI Codex

Preview with `sac accounts sync-openai --dry-run`. The preview reports arguments
only and does not read login material or determine the account identity.
`--yes` approves the local copy; it does not log in or verify model access.

Run `sac accounts sync-openai --yes` to collect the active Codex login into
`~/.scitex/agent-container/accounts/openai/<account-slug>/auth.json`. The
provider directory is part of storage identity, so `openai:<account-slug>`
cannot collide with the legacy Claude store at `accounts/<account-slug>/`.
The source login is read from `$CODEX_HOME/auth.json`, falling back to
`~/.codex/auth.json`. For ChatGPT login mode, SAC decodes display-only claims
from the local ID token: email, display name, ChatGPT account ID, plan,
organization, subscription dates, and last refresh time. This decoding is for
status display only and is never used as an authorization decision.

Codex agents on the same account share this stored file: the agent's
`CODEX_HOME/auth.json` is a symlink to it and the account folder is mounted in
the container, so a login renewed by one agent reaches the others. Sessions stay
in the agent's own `CODEX_HOME`. `codex logout` inside one agent logs out every
agent on that account. The `~/.codex` login on the host stays a separate copy,
and a Codex refresh token works once, so give sac its own login instead of
sharing the one you use directly.

The extractor returns an explicit allowlist. It never returns the ID, access,
or refresh token, and never returns `OPENAI_API_KEY`. API-key login mode shows
only that the mode is configured because no user identity claims are available.

OpenAI contributes every collected Codex identity to the combined account
view. `SCITEX_GENAI_CODEX_HOMES` remains an explicit override. Rotation of
OpenAI accounts is performed by the gateway; Claude Code OAuth rotation
remains SAC-managed. The gateway always invokes its rotation selector,
including when the candidate list contains exactly one account.

### Claude Code harness with Codex subscriptions

SAC uses the nested `spec.claude.provider` backend axis for this mode. Do not
set the top-level `spec.harness: openai`: that selects the OpenAI Agents SDK
and replaces the Claude Code harness.

Start the scitex-genai gateway with its account homes and a local gateway key:

```bash
pip install 'scitex-agent-container[codex]'
sac accounts sync-openai --yes
export SCITEX_GENAI_GATEWAY_API_KEY="$(openssl rand -hex 32)"
scitex-genai-gateway --host 127.0.0.1 --port 18765
```

Then declare the backend in an agent spec:

```yaml
spec:
  # Omit top-level provider, or keep its default `anthropic` value.
  claude:
    provider: codex
    model: gpt-5.6-sol
    flags:
      - --dangerously-skip-permissions
      - --effort=medium
```

The gateway discovers the collected Codex homes, keeps sessions sticky, ranks
accounts by available usage-window headroom, spreads concurrent sessions, and
rotates away from temporary rate limits. Therefore Codex account files are
configured on the gateway, not repeated in each agent's
`claude.credentials_files`. The gateway key authenticates only the local SAC
to gateway hop; Codex OAuth tokens remain in each `auth.json`.

## One Claude login for several agents

`claude setup-token` prints a one-year token for a Claude subscription. Unlike
a `.credentials.json`, it is never renewed, so any number of agents can use it
at the same time. Store it in a file only you can read and name the file:

```yaml
spec:
  claude:
    token_file: ~/.scitex/agent-container/claude-login/token
```

- With several accounts, log in to each once and name them all with `*`. Every
  start takes the account with the most quota left per hour until its weekly reset:

  ```bash
  sac accounts add-token work private   # one browser approval per account
  sac accounts check-tokens             # quota used, per account
  ```

  ```yaml
  spec:
    claude:
      token_file: ~/.scitex/agent-container/claude-login/*/token
  ```

- Quota that is not used before the weekly reset is lost. To hear of it in time:

  ```bash
  sac accounts check-tokens --left-over-above 30 --within 24h \
      --alarm-command /home/me/bin/send-alarm
  ```

  An account with more than 30 % left at most 24 hours before its weekly reset is
  `left-over`. The alarm command gets one line of text for it on standard input, once per
  account and reset; when it fails, the next run tries again. An account whose quota or
  reset time could not be read is `unknown`; that is only in the output and the exit
  status, not in the alarm. Exit status: 0 all accounts were read, 1 the alarm command
  failed, 2 an account is unknown. Only accounts of `add-token` are looked at, not Codex.
- A running agent keeps its account until its next restart.
  `sac agents resume-rate-limited --apply --switch-account` restarts agents that
  are at their limit on an account with quota left. They keep their conversation.
  An agent that runs on another engine than its spec names (`restart --engine`)
  first gets another account of that engine, then one of its spec.
- Add `--move-before-limit` to that command to move a Claude Code agent shortly
  before its limit, so that the limit does not stop it in the middle of a turn:

  ```bash
  # changes no agent; says for each one why it would or would not move
  sac agents resume-rate-limited --switch-account --move-before-limit
  sac agents resume-rate-limited --apply --switch-account --move-before-limit
  ```

  An agent moves when its account has less than 10% left and the account that a
  start would take has at least 20 percentage points more. It must be idle: no
  turn, no unsent text, no background shell or subagent. It moves early at most
  once in three hours, and one pass sends at most one agent to the same account.
  An agent that is never idle in this sense moves at its limit, as before. Codex
  agents also move only at their limit.
- When no Claude account can run, an agent can go on with Codex. This needs both:
  the engine in its spec ([`engine_when_used_up`](spec-reference.md#specengine_when_used_up--where-to-go-when-every-account-is-used-up))
  and a flag in the command:

  ```bash
  # changes no agent; says for each one what it would do and why
  sac agents resume-rate-limited --switch-account --engine-when-used-up
  sac agents resume-rate-limited --apply --switch-account --engine-when-used-up
  ```

  The conversation then goes to OpenAI. The agent comes back when it is idle, has
  been on Codex for at least 5 hours, and a Claude account has 30% or more left.
  When all GPT accounts are used up too, it comes back as soon as any Claude
  account can run. This works for every agent that logs in with a one-year token:
  `claude.token_file`, with or without a `*`, or `claude.account` with a stored token.
  With `--several-accounts-only` too, because the other engine is a second choice. An
  agent with a browser login does not change: sac cannot ask that login for its
  quota and would not know when to come back. The host needs
  `sac agents install-converter` once. Every change of the engine shortens long
  tool output in the conversation.
- After an account change the agent continues its conversation, also with browser
  logins: Claude Code then asks whether to copy the session to the new account,
  and sac answers yes. The new account can read the whole history, so name only
  logins that may see it.
- Codex works the same way. Its logins renew themselves and are shared by all
  agents through one file per account:

  ```bash
  sac accounts add-codex work private
  ```

  ```yaml
  subscription:
    provider: openai
    account: "openai:*"
  ```
- `account: NAME` uses the same token once `sac accounts add-token NAME` has
  stored one. Without it, and also with no login setting at all, Claude reads
  its role, skills and settings from the login folder (the account's folder, or
  the host's `~/.claude`) and not from the agent's own home. sac says so at
  every start.
  An agent that worked that way before starts a new conversation when it gets
  its token: the earlier ones stay in the login folder, under `projects/`.
- `token_file` cannot be combined with `account`, `credentials_file`, `credentials_files`
  or `provider`.
- sac refuses to start when the file is missing, readable by others, or holds
  anything but one token.
- `ANTHROPIC_API_KEY` from the host is not passed on, because Claude Code would
  use it instead of the token.
- Remote Control and claude.ai connectors do not work with such a token.

The remainder of this document is **Claude Code-specific reference
material**: the on-disk files Claude Code manages for a user, and which
fields `scitex-agent-container` is allowed to read and surface. It applies
when an agent runs a Claude-family harness; the formats below are
Anthropic's, not sac's.

## Claude Code files

### `~/.claude.json`

The main per-user settings JSON managed by Claude Code itself. Top-level
keys relevant to agent orchestration:

- `oauthAccount` (subdict): `accountUuid`, `emailAddress`, `organizationUuid`,
  `organizationName`, `billingType`, `accountCreatedAt`,
  `subscriptionCreatedAt`, `hasExtraUsageEnabled`, `displayName`,
  `organizationRole`.
- `hasAvailableSubscription` (bool)
- `cachedExtraUsageDisabledReason` (str, e.g. `"out_of_credits"`)
- `overageCreditGrantCache` (obj)
- `numStartups` (int)
- `installMethod` (str)
- `claudeCodeFirstTokenDate` (str)
- `firstStartTime` (str)
- `hasCompletedOnboarding` (bool)
- `passesEligibilityCache` (obj)
- `changelogLastFetched` (str)
- `lastReleaseNotesSeen` (str)
- `skillUsage` (obj)

Any other keys (model caches, feature flags, editor state, MCP server
definitions, per-project history) are considered opaque and MUST NOT be
surfaced by our tooling.

### `~/.claude/.credentials.json`

OAuth tokens for Claude.ai. Contains (inside a `claudeAiOauth` subdict):
`accessToken`, `refreshToken`, `expiresAt`, `scopes`, `subscriptionType`,
`rateLimitTier`.

**RULE: this file MUST NEVER be read or emitted by scitex-agent-container
tooling except for the non-secret strings `subscriptionType` and
`rateLimitTier`.** The extractor must not load, log, cache, or transmit
any other field from this file. Tokens are the highest-sensitivity
material on the host.

### `~/.claude/settings.json`

Per-user Claude Code settings. Common keys: `permissions`, `statusLine`
(command used to render the bottom bar; sac agents run `sac-statusline`),
`enabledPlugins`. Contains no secrets but may reveal which plugins /
skills are enabled.

## Fleet hosts

On hosts running the Claude Code harness, each fleet host carries
exactly one Claude Code OAuth identity, shared by all tmux-managed
agents on that host:

| Host              | Domain role            | Credential home |
|-------------------|------------------------|-----------------|
| MBA               | fleet hub              | `~/.claude/`    |
| NAS               | scitex.ai              | `~/.claude/`    |
| spartan           | GPU worker             | `~/.claude/`    |
| ywata-note-win    | Windows/WSL            | `~/.claude/`    |

All tmux panes on a host inherit the same `~/.claude.json` +
`~/.credentials.json`, so any head-agent view of "Claude account" is
per-host, not per-agent.

## What NOT to emit

The extraction layer MUST strip any field whose key or stringified value
contains any of these substrings (case-insensitive):

- `accessToken`
- `refreshToken`
- `sk-ant-`
- `Bearer ` (with trailing space)
- `secret`
- `apiKey`
- `claudeAiOauth`

A post-extraction guard asserts the returned dict contains none of the
above in either keys or values, and raises if violated.

## Safe metadata fields (whitelist)

`read_credentials_metadata()` returns a flat dict with exactly these
keys. Fields unavailable on disk are returned as `None`.

From `~/.claude.json` `oauthAccount`:

- `account_uuid`
- `email_address`
- `organization_uuid`
- `organization_name`
- `billing_type`
- `account_created_at`
- `subscription_created_at`
- `has_extra_usage_enabled`
- `display_name`
- `organization_role`

From `~/.claude.json` top level:

- `has_available_subscription`
- `cached_extra_usage_disabled_reason`
- `num_startups`
- `install_method`
- `claude_code_first_token_date`
- `first_start_time`
- `has_completed_onboarding`

From `~/.claude/.credentials.json` `claudeAiOauth` (only these two):

- `subscription_type`
- `rate_limit_tier`

From `~/.claude/settings.json`:

- `status_line_command`
- `enabled_plugins`

Any addition to this list requires updating both this doc and the
whitelist in `src/scitex_agent_container/credentials.py`.


## Cards store credential synchronization

`sac agents sync-cards-store-credential --agent worker --to peer-a --dry-run --json`
previews one role's canonical Cards store credential. The role is derived as
`<current OS user>__<agent argument>`. `--pgpass` selects the owned private source
passfile (default `~/.pgpass`). Preview reads that file and sends the credential
over SSH stdin to each explicitly selected peer's SAC receiver. It validates
remote passfiles without changing them; it is not an offline argument preview.
Only use peers authorized to receive this credential.

After reviewing the peer results, replace `--dry-run` with `--yes` (`-y` or
`--apply`). All peers must pass preflight before any apply begins. This does not
make the later writes across hosts transactional: a failure during apply can
leave earlier peers updated. Each receiver atomically writes only the exact
`(host, port, database, role)` row, retains unrelated rows, and uses mode `0600`.
Source credentials that disagree for the same role are refused. Passwords are
excluded from argv and result output. Root-level and command-level `--json`
select the same structured result. Conflicting preview/approval flags are
refused before identity derivation, passfile reads or SSH.

The implementation is `cli_pkg/_agents_sync_cards_store_credential.py`;
`tests/scitex_agent_container/cli_pkg/test__agents_sync_cards_store_credential.py`
covers passfile preservation, source ambiguity, all-peer preflight and CLI
approval/JSON forwarding. These controls do not establish live fleet access or
PostgreSQL authentication.


## Cards direct notification credentials

For the separate session endpoint used by PostgreSQL LISTEN, see
[Cards notification credentials](cards-notify-credentials.md). That command
derives local passfile rows from declared pooled/direct endpoints; it does
not synchronize them to peers or verify database authentication.
