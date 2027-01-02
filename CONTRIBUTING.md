# Contributing to scitex-agent-container

`sac` is a thin, declarative container wrapper for agents — Docker /
Podman / Apptainer underneath, an SDK-persistent runner inside.
Contributions follow the SciTeX ecosystem conventions; the canonical
reference lives under `~/.claude/skills/scitex/general/`.

## Quick path

```bash
git clone https://github.com/ywatanabe1989/scitex-agent-container.git
cd scitex-agent-container
pip install -e ".[dev]"     # pulls fastmcp + pytest-asyncio so the full
                            # test suite (including tests/.../_mcp/ and
                            # async A2A inbox tests) runs out of the box.
# Need every optional surface (telegram + slurm + docs as well)?
#   pip install -e ".[all]"
pytest tests/
scripts/install-git-hooks.sh   # one-time: points core.hooksPath at .githooks/
                               # so the repo's hooks ACTUALLY RUN
```

## Git hooks

`scripts/install-git-hooks.sh` sets `core.hooksPath` to the version-controlled
`.githooks/`. Run it once per clone. `.git/hooks` is untracked, so a fresh clone
otherwise starts with no hooks and no way to notice.

| hook | what it runs |
|---|---|
| `.githooks/pre-commit` | the pre-commit framework (`.pre-commit-config.yaml`) — fast, bounded, deterministic checks |
| `.githooks/pre-push`   | `ruff --select F401,F811` + a direct-push guard on `main`/`master` |

**Pre-commit is not a gate. CI is the gate.** Pre-commit runs fast, bounded,
deterministic checks and **does not run the test suite** — that is scitex-dev's
fleet policy (`_skills/general/05_development/15_pre-commit-policy.md`), enforced
mechanically by audit rule **PS-HOOK-001** (severity E). Tests belong in CI,
which already runs the full suite on three Python versions on every push.
Pre-commit's only job is saving you a wasted CI cycle.

Until 2026-07-15 none of this actually executed: the framework's shim was never
installed, and `core.hooksPath` pointed at the absolute `.git/hooks`, which
shadowed `.githooks/`. The conventions were advertised as hook-enforced and were
enforced by nothing — which is why the CI ruff job exists at all
(see the comment at the top of `.github/workflows/lint.yml`).

## Branch model

- `main` — release-only; takes a release from `develop`. A release tag must be a commit
  that a pull request made on `main` (see [Release](#release)).
- `develop` — default integration branch; PRs from feature branches land here.
- `feat/<short-name>` / `fix/<short-name>` — feature branches; merge into
  `develop` once tests are green.

The release flow `develop → main` is gated by CI (Test, SciTeX Quality,
Docs, SDK runtime smoke). See `.github/workflows/`.

### Automated merges and holds

`.github/workflows/auto-merge-to-develop.yaml` runs about every 15 minutes
and attempts ordinary merges of eligible PRs targeting `develop`.
It does not bypass branch protection. Its eligibility checks and GitHub's
required checks and reviews must permit the merge. An automated merge does
not, by itself, establish that a person reviewed the changes.

**To stop that, put a hold on the PR — a hold the automation can actually read:**

- add a **`hold`** or **`do-not-merge`** label (one click in the GitHub UI), or
- convert the PR to a **draft**.

The sweep refuses a held PR on every tick and says so in its run log, naming the
PR and the marker. A hold spends no merge budget, so holding one PR never delays
anyone else's. Removing the marker makes the PR eligible for consideration
on a later tick; it does not override outstanding checks or reviews.
Deciding not to merge something and telling only your teammates is not a
hold; on 2026-08-12 a PR held exactly that way was merged anyway, because nothing
in the repository knew.

**Every automated merge leaves a comment on the PR before it merges**, naming the
workflow and its reasons. That comment is the audit trail: every agent, workflow
and human here acts through the same GitHub account, so the `merged_by` name on a
merged PR cannot tell you whether anybody read the diff. If you find such a
comment, it identifies an automated merge; inspect the review records separately.

The separate `autobump-release-sweep.yaml` creates version-bump PRs only
when armed and outside dry-run mode. It requests normal CI on a new bump
branch once, preserves an open bump PR across later ticks, and attempts a
protected merge. It requires an observed `MERGED` PR state before resolving
the merge commit and creating a tag. A queued or refused merge creates no tag.
If the initial CI request fails, the PR remains available for investigation;
later ticks do not force reruns or discard its checks and reviews.

## Running tests

```bash
pytest tests/                                  # full suite (default)
pytest tests/scitex_agent_container/_mcp/      # MCP surface only
pytest tests/scitex_agent_container/runtimes/  # container / SDK runtime
pytest -m integration                           # opt-in expensive integration
```

Tests must mirror src layout: every `src/scitex_agent_container/<path>/<file>.py`
has a matching `tests/scitex_agent_container/<path>/test_<file>.py`. The
`scitex-dev ecosystem audit-project` linter enforces this.

## Linting and audits

```bash
ruff check src/ tests/                          # local edit-time lint
scitex-dev ecosystem audit-all scitex-agent-container
```

A narrower **`ruff check --select F401,F811`** also runs as a pre-push
gate (`.githooks/pre-push`, armed by
`scripts/install-git-hooks.sh`) and as a CI job
(`.github/workflows/lint.yml`) on PRs + pushes to `develop`/`main`.
Scope is intentionally narrow (unused-import + redefinition only) — the
local edit hook stopped autofixing F401 so subagent multi-step edits
aren't sabotaged mid-flight; the pre-push + CI gates are what catch a
genuinely-unused import before it lands. Tighten the `--select` set
once the broader pyproject.toml ruleset baseline (~100 pre-existing
E/F/W/I violations) is triaged.

Covers CLI hygiene (mutating verbs need `--dry-run`/`--yes`; help blocks
must include `Example:`), MCP tool naming, project structure (CHANGELOG,
CONTRIBUTING, examples/, mirror tests), Python API exports.

## Coding conventions

- **Container-only.** No bare-metal runtime branches. Container engines
  are `docker`, `podman`, `apptainer`. SLURM and CLI/TUI paths were
  removed in F-CS17.
- **CLI shape**: noun-verb leaves under `cli_pkg/<noun>_group.py`. Renames
  hard-error per scitex CLI §5.
- **Auth**: `SAC_ANTHROPIC_API_KEY` is sac's namespaced handoff; the
  runner translates it at the SDK transport boundary. Do not synthesise
  `ANTHROPIC_API_KEY` on the host side — that's the operator's choice.
- **State**: per-host PostgreSQL, reached through `scitex_dev.store`; the
  `_state/state_store*.py` modules are the accessors. JSON registry support
  exists only via `sac store migrate` for legacy import.
- **Comments**: write *why*, never *what*. No comments on simple lines.

## Filing changes

1. Open or pick up an F-CS item in `GITIGNORED/FEATURE_REQUESTS.md` (gitignored
   local backlog) or a GitHub issue.
2. Branch off `develop`.
3. Land tests alongside code (TDD strongly preferred for new lifecycle code).
4. Update `CHANGELOG.md` `[Unreleased]` section.
5. PR into `develop`. CI must be green.

## Release

1. Version bump (`pyproject.toml`) + `CHANGELOG.md` in a `chore(release)`
   PR into `develop`.
2. Promote `develop → main` in a pull request. Every check must be green on it,
   `lint` too: the release reads the checks of this pull request and runs no
   tests of its own.
3. Tag **the commit that this pull request made on `main`** (`vX.Y.Z`) and push
   the tag. `.github/workflows/pypi-publish-and-github-release-on-tag.yml` then
   builds, inspects and publishes to PyPI and makes the GitHub release. It is the
   standard program of all SciTeX packages; do not change it here.
   Then `check-pypi-after-release.yml` looks whether PyPI serves the version; when it is
   red, the tag exists and the package does not.

A tag on a `develop` commit is refused ("is not a step of main").

## License + CLA

Code is AGPL-3.0-only. PRs require CLA acknowledgement (the bot will
prompt on first contribution). See `LICENSE` and `signatures/cla.json`.
