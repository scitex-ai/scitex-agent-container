# Harness-neutral worktree policy gate

SAC owns worktree policy. It decides every allow/deny in-process
(`_lifecycle/_worktree_policy_engine.py`) from the selected manifest plus
real Git inspection, and records the manifest/projection identity on the
launch. Resolution order: `SAC_WORKTREE_POLICY_PATH`, else the per-host
state copy at `~/.scitex/agent-container/worktree-policy/` when present,
else the bundled `_baseline_assets/worktree_policy/worktree-policy.json`.
No operator-side executable is required. Operators who keep their own policy
executable can still pass its path as `cli_path`; the engine schema and this
page document the contract it must honor.

## Discovering policy operations

`sac worktree policy --help` lists the native operations. Command discovery
also exposes each operation's required paths, intent choices and projection
approval options from the same parser used to validate execution. Discovery
does not inspect a repository, read a selected manifest or generate projections.

Policy decisions remain JSON. Invalid arguments return a JSON error and exit 3;
a denied request exits 2. `generate-projections --dry-run` previews supplied
arguments without reading the manifest, while writes require explicit `--yes`.

## Launch behavior

Before a write-capable `kind: Agent` task starts, SAC:

1. validates its generated projections are current;
2. inspects the authored `spec.workdir`;
3. resolves a stable, agent-owned linked worktree and authorizes
   any provisioning command against the engine;
4. changes the in-memory runtime workdir to that linked worktree; and
5. authorizes edit context there immediately before launch.

`spec.workdir` is the authored project path. When it names the primary checkout,
SAC chooses the topic branch automatically from the agent name; there is no
branch-name field in the spec. The slug lowercases the name, replaces groups of
non-alphanumeric characters with `-`, strips edge hyphens, and keeps at most 48
characters. SAC appends the first eight hexadecimal characters of SHA-256 of
the original name:

- Folder: `<spec.workdir>/.worktrees/sac-<slug>-<name-hash>`.
- Branch: `feature/sac-<slug>-<name-hash>`.

For `scitex-infrastructure-lead`, these become
`.worktrees/sac-scitex-infrastructure-lead-68bd473b` and
`feature/sac-scitex-infrastructure-lead-68bd473b`.

To choose an existing topic branch explicitly, set `spec.workdir` to its linked
worktree path. The checker must approve that branch, and SAC records ownership
of a clean explicitly selected worktree. A dirty unowned linked worktree is
refused. An existing automatically selected target without SAC ownership is
also refused, even if clean; SAC does not silently adopt it.

Ownership is recorded at
`~/.scitex/agent-container/runtime/<agent>/worktree-owner.json`, including the
spec, session/resume, and incarnation identity. A subsequent incarnation of
the same agent reuses the owned worktree, including unfinished changes, and
refreshes the runtime identity in that record. The agent may have changed to
another topic branch since the last start, in a worktree that SAC made as well
as in one that `spec.workdir` names: SAC starts with the worktree as it is and
records the branch that is checked out. Agent, repository and worktree must
still match. The record also holds a random token,
which SAC keeps in two more places: in git's own folder for that worktree
(`.git/worktrees/NAME/sac-worktree-id`) and in the checkout (`.sac-worktree-id`,
hidden from `git status` by a line in `.git/info/exclude`). All three must be
equal, so another worktree at the same path is refused, also after
`git worktree repair`. A token file that is a link, not a plain file, holds
something else or is tracked by git is refused. `git clean -x` deletes the token;
the next start then asks for the approval below.

A record from before the token gets it once, at the next start, if git's files
prove the worktree: its name, a log that begins on the branch SAC made, and a
`.git` file that nobody wrote again since the creation (newer versions of git also
write it in `git worktree move`). Otherwise the start is
refused, and a person or the operating agent approves the folder:

```
sac agents restore-worktree NAME --expected-tip $(git -C WORKTREE rev-parse HEAD)
sac agents restore-worktree NAME --expected-tip COMMIT --yes --receipt-sha256 SHA
```

The first command shows branch, commit and open changes; the second approves
exactly that. The SHA covers which folder it is (path, device, inode), the branch,
the commit, the token, the index and the content of every tracked and untracked
file. It is computed again right before the approval; if anything differs, nothing
is approved and the new receipt is shown. Ignored files are counted, not covered.
The index counts by its bytes: a `git status` in that folder between the two
commands can write it anew, and then the new receipt is the one to approve.
Looking starts no program that the repository names (filter, hook, monitor,
external diff). Files that git stores in another form, as with LFS, are
therefore always listed as changed.
Stop the agent before you look. Both leave the files of the agent as they are.

A protected branch is refused, and so is a detached HEAD, because
commits made there belong to no branch.

SAC never copies, deletes, commits, or resets existing work. It refuses a dirty
authority checkout, an unowned dirty linked worktree, an owner mismatch,
or a target whose Git identity changed. This makes migration explicit: preserve
or move existing authority-checkout changes first, then rerun
`sac agents explain <name>` or `sac agents start <name> --dry-run`. A clean
authority checkout needs no manual migration; the real start provisions the
planned worktree.

The gate starts no filter of a repository. A file with a filter program, LFS
included, is clean only while it is untouched since git last looked into it; that
is read from the index. A touched one cannot be judged: the start is refused with
the file, the filter and the way out, which is to run `git -C PATH status` yourself
and start again.

Git writes the files of a new checkout and then the index. The last ones can be as
new as the index, and then nobody can tell either. A restore of such a repository
says that it is not verified, names the files and keeps the folder. Run `git status`
there and approve the folder with the same two commands as above.

Dry-run and explain execute the same projection checks and render the authored
workdir, planned resolved workdir, branch, action, and hashes without creating
the worktree. A dry-run plan is evidence, not reusable permission. Production
launch repeats validation and obtains edit authorization against the created or
reused worktree. A restart is checked before the old process is stopped;
a supervisor restart repeats the gate.

Any timeout, denial, stale generated projection, invalid hash, identity
change between checks, dirty/conflicting ownership, failed provisioning,
or unreadable manifest refuses launch. There is no permissive
fallback.

## Recovering an absent owned checkout

`sac agents restore-worktree NAME --expected-tip FULL_COMMIT_ID --dry-run` is an explicit
dry-run operation on the agent's declared owning host. It reads the existing
canonical runtime ownership record and asks the policy engine's
`check-owned-restore` verb to approve only that recorded missing path and
retained existing branch, which is the one SAC made. When the record names
another branch, the receipt says so. The authored workdir must name either the recorded
primary repository or the exact recorded checkout. The command emits JSON with
the owner digest, primary branch/HEAD/status, retained full tip, worktree
registration digest, policy/projection hashes, exact Git argv and receipt hash.

After reviewing that receipt, apply the same operation with
`--yes --receipt-sha256 RECEIPT_SHA256` (`-y` and `--apply` are aliases).
Explicit `--dry-run` conflicts with approval and is refused before inspection.
SAC refuses changed receipts,
serializes official restores, repeats neutral approval immediately before
normal `git worktree add PATH EXISTING_BRANCH`, and verifies the result. It
preserves primary branch/content/HEAD, ownership bytes, retained branch tip
and history. It does not use force, create a branch, reset, delete, adopt a
checkout, or launch an agent. A postverification failure preserves the
checkout for inspection.

This bounded capability requires an explicitly enabled neutral manifest and
fresh generated projections. General `check-shell` and launch gates retain
their existing rules. If the primary's current branch is unsuitable for the
normal launch gate, author the spec workdir as the matching restored owned
checkout, then perform the ordinary launch preflight. Restoring committed
branch content cannot recover absent uncommitted files.

The SAC suite uses a subprocess protocol fixture for hermetic mechanics tests
of the external-CLI opt-in path. New default-path coverage exercises the
in-process engine directly with real Git repositories
(`test__worktree_policy_engine.py`).
To run its additional cross-repository contract against an actual external
policy executable, set `SCITEX_WORKTREE_POLICY_TEST_CLI` to its reviewed
path and run
`tests/scitex_agent_container/_lifecycle/test__worktree_restore.py`; the neutral
repository independently tests all approval and refusal shapes with real Git.

## Runtime and container compatibility

Resolution happens on the host. The container does not need dotfiles or a
harness-specific policy hook. SAC passes the resolved host path through the
existing runtime adapter, so the container's normal bind plan must cover it.
Whole-home binds used by the current Hub/application specs naturally cover
their repository-local `.worktrees` paths. A narrower mount that does not cover
the resolved path remains visibly invalid in `agents explain`; SAC does not
guess a container mapping.

The accepted proof is persisted on the incarnation as `policy_sha256` and
`projection_sha256`, and in
`compiled_spec_json.launch_artifacts.worktree_policy` with authored/resolved
workdirs and the engine-approved context.

`kind: AgentProxy` is outside this gate because it launches no mutation-capable
agent harness.

## Capability boundaries and drift

| Surface | Responsibility |
| --- | --- |
| Manifest + engine | Sole executable decision contract and policy identity. |
| SAC lifecycle | Resolve ownership, invoke the engine, fail closed, and persist evidence. |
| External CLI opt-in | Transport only when configured; it must honor the engine schema. |
| MCP | Transport only; it must call the engine rather than reproduce decisions. |
| Hooks | Harness event adapters, never cross-harness authority. |
| Skills/prompts/docs | Generated guidance or hash-validated projections only; never authorization. |
| Commands | User-facing wrappers around executable behavior, never policy. |

SAC ships no worktree-policy skill or launch prompt containing a second copy of
the rules. Host AGENTS/CLAUDE/HERMES explanatory projections are accepted only
when the engine's `check-projections` result is current and hash-valid. Editing
prose cannot change a launch decision. Consult the bundled manifest and the
engine module for the current rules rather than this document.

The external-CLI opt-in boundary is tested with the executable fixture under
`tests/scitex_agent_container/_lifecycle/_fixtures/worktree-policy/`. It models
the CLI protocol and real Git worktree operations, not a second policy engine.
The engine itself is tested in-process with real Git repositories.


## Inspecting the policy interface

```bash
sac worktree policy --help
sac worktree policy inspect --repo /path/to/repository
sac worktree policy assert-context --repo /path/to/repository --intent edit
sac worktree policy check-projections
sac worktree policy generate-projections --dry-run
sac worktree policy generate-projections --yes
```

The delegated help displays the full command path and concrete examples.
Standalone policy entry points retain their own calling program name; the
Python parser/main functions accept an optional keyword-only `prog` for host
adapters. This controls help text, not policy admission or operations.

Inspection reports Git context. Edit admission is a separate `assert-context`
request; a successful inspection is not permission to edit. Policy decisions
remain JSON on stdout, with diagnostics on stderr: allow exits 0, deny exits 2,
and argument/policy errors exit 3. `--help` exits before executing an operation,
including `generate-projections`; it does not generate policy files. Actual
projection generation requires explicit `--yes` (or `-y`) before policy selection
or filesystem access. Without approval it returns a typed JSON error with exit 3;
`SAC_ASSUME_YES` does not bypass this check. The preview runs before approval
and remains non-authorizing even with `--yes`. Approved generation retains its
host-configuration semantics. This help correction changes no hook, projection,
authority-checkout or launch-admission rule.

`generate-projections --dry-run` exits 0 with a JSON argument plan, including
`allowed=false`, `decision="preview"`, `dry_run=true` and
`scope="arguments_only"`. It reports supplied policy/output paths without
resolving defaults, reading policy contents, checking projections or creating
files. Omitted paths remain null. No policy/projection hash or edit permission
is established. The existing lifecycle CLI adapter rejects this preview as an
authorization result, despite its zero exit code.

CLI startup may still read its global configuration/version cache and initialize
logging. This is not a whole-process no-I/O guarantee. Ordinary generation keeps
its host-configuration behavior; its normal policy selection occurs after
argument parsing. This does not change the engine's admission rules, generated
rule contents, hashes, hooks or custom-CLI opt-in.

Source and controls: `_worktree_policy_cli/_cli.py`, `_cli_preview.py`,
`tests/scitex_agent_container/_worktree_policy_cli/test__cli_preview.py`,
`test__cli.py`, and `_lifecycle/_worktree_policy.py`'s CLI result admission.
These scoped checks do not qualify arbitrary external policy executables,
deployed hooks, launch supervision or served documentation. Existing external
generation callers must add explicit approval before adopting this change.
Generation approval controls are in the existing `test__cli.py` module.
