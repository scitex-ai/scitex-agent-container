# Apptainer Images

## Builtin layers

The common base carries the supported agent programs; application layers add
domain dependencies on top:

| Tag       | What's inside                                                                                               | When                                   |
|-----------|-------------------------------------------------------------------------------------------------------------|----------------------------------------|
| `:base`   | Ubuntu 24.04 + dev tools, Node 22, pinned Cards source, pinned Hermes 0.21.2 and its official TUI | **Default** when `spec.image` is unset |
| `:scitex` | `FROM :base` + ffmpeg + portaudio + `scitex[all]` + claude-agent-sdk + sac itself                           | Optional heavier layer                 |

Hermes is a capability of `:base`, not a separate `:hermes` layer. The build
stages one immutable upstream commit and uses Hermes' frozen lockfile; the
recipe verifies both the installed version and official TUI artifact. Other
harnesses still have to be present in the selected image — an `openai` agent
needs the `openai-agents` SDK, and a `codex` agent needs `openai-codex` plus
its pinned CLI-binary wheel.

The runtime Cards client is installed from an immutable staged Git commit,
with its commit marker and #1003 DM/doorbell symbols checked during the build.
This is intentional when a required merged fix is newer than the latest PyPI
release: neither the local nor Spartan build path asks a live package index to
choose the Cards code that enters the image.

Recipes ship in the pip wheel — no need to clone the repo to run `sac image build`.
Built artifacts live under `~/.scitex/agent-container/containers/`, never in git.

```
<site-packages>/scitex_agent_container/containers/
  apptainer-{base,scitex}.def    ← canonical SSoT (`:base` includes Hermes)
  apptainer-workspace.def        ← image for customers of SciTeX Hub
  parts/                         ← TeX, fonts, repeated downloads: used by all
```

## Cross-package convention: `~/.scitex/<pkg>/{containers,bin}`

Sac owns `~/.scitex/agent-container/` for its own (base / scitex) artifacts.
Other scitex-* packages own their own siblings under `~/.scitex/<pkg>/`:

```
~/.scitex/
├── agent-container/containers/    ← sac's own SIFs (base, scitex, ...)
├── writer/containers/             ← scitex-writer's SIFs (texlive, mermaid, ...)
└── <pkg>/containers/              ← any future package follows the same shape
```

`sac image list` scans `~/.scitex/*/containers/*.sif` generically — sac
does **not** know any other package by name, and new packages light up
automatically with no sac code change. Each owning package ships its
own installer CLI (e.g. `scitex-writer install texlive-sif`) that drops
its SIF at the conventional path. Wrapper agents bind from there
(`~/.scitex/writer/containers/texlive.sif:/opt/texlive.sif:ro`).

This mirrors the `scitex_dev.*` entry_points pattern already in use
across the ecosystem (`scitex_dev.docs`, `scitex_dev.skills`,
`scitex_dev.linter.plugins`, `scitex_dev.jobs`): each package owns its
own surface, the aggregator never hard-codes downstream names. Per
operator design 8566; ecosystem doctrine of minimal scope.

## Build

```bash
sac image build           # :base SIF (default; OS + dev tools, ~15-25 min)
sac image build scitex    # :scitex SIF (FROM :base + scitex[all], ~10-20 min)
sac image build workspace # image for customers of SciTeX Hub: no agent, no SAC
sac image build --sandbox # writable sandbox dir instead of frozen SIF
```

`workspace` is not a layer of the agent images. It is described, together with
`sac image verify-no-secrets`, in the skill page `24_image-build.md`.

Builds and activation use a per-layer `.build.lock`. Keep each lock as its own
regular file: symlinked, hard-linked, and non-regular entries are refused before
owner metadata is written. This checks the opened final entry, not ancestor
directory containment.

Image builds have a stricter source-authority check than read-only commands.
When SAC is editable-installed from one checkout but ``PYTHONPATH`` would load
another, the console entry point stops before importing the build command or
creating its artifact directory. The error prints both observed roots. Unset
the stale override, or deliberately select the canonical editable checkout:

```bash
unset PYTHONPATH
# or, when an explicit source path is required:
PYTHONPATH=/path/to/canonical/checkout/src uv run sac image build base -y
```

The scientific recipe resolves `scitex[all]>=2.30.9`, staged SAC with its
`[all,dev]` extras, staged Cards and the tool/provider requirements together.
Both uv and pip rebuild the staged distributions with normal dependency
resolution enabled. A final `pip check` refuses incompatible inherited
packages before system provisioning. The compatible umbrella cohort must be
published before this layer can build; publishing the SAC CLI or building
`:base` does not imply that `:scitex` is available or qualified.

## Versions of the Workspace image

```bash
sac image build workspace --yes                        # -> built
sac image list-versions [--json]
sac image set-verdict 2026-1227-223015 --passed     # -> current
sac image set-verdict 2026-1227-223015 --failed "no PDF of a paper"
sac image remove-ended-versions --in-use-command CMD [--apply]
```

A new image is built in `scitex-workspace/new/`. It moves to the other images only
when the checks of the recipe and `verify-no-secrets` pass. The list of own names is
required (`--own-list`, or the usual place). Otherwise the command ends with status 1
and one line, and the refused file stays in `new/` until the next build. A new version
is `built`: the links `scitex-workspace.sif` move only when a trial has passed.

| `state` | Meaning |
|---------|---------|
| `built` | Passed all checks of the build, waits for the verdict of a trial |
| `current` | The one new projects get; at most one |
| `kept` | Was current; may be used up to and including `ends_on` |
| `failed` | Did not pass its trial, or turned out to be bad later, see `reason` |
| `ended` | The image is removed; the entry and the package list stay |

`--passed` makes the version `current`; the one before becomes `kept` and `last_good`,
with `ends_on` 30 days later. `--failed` for a `built` version changes only that version.

`--failed` for the `current` version is the way back: the `last_good` one becomes
`current` again (`ends_on` null), and until the next `--passed` no version is
`last_good`. Without a last good version, or when its image is missing, this is refused.

The same verdict again changes nothing (status 0). For a version that passed and was
replaced since, `--passed` says so and does not make it current. Any other verdict is
refused (status 1).

The list is `~/.scitex/agent-container/containers/scitex-workspace/versions.json`. Only
these commands write it, each time as a whole. Newest first:

```json
{
  "schema": 1,
  "image": "scitex-workspace",
  "versions": [
    {
      "version": "2026-1227-223015",
      "built_at": "2026-12-27T13:58:40+00:00",
      "sha256": "9f2c...",
      "size_bytes": 3912445952,
      "state": "current",
      "reason": null,
      "ends_on": null,
      "last_good": false,
      "packages_file": "scitex-workspace-2026-1227-223015.packages.json"
    }
  ]
}
```

Every field is always there. `built_at` is UTC, `ends_on` a date (UTC) or null, `reason`
a text or null, `packages_file` a file in the same folder. The image is
`<image>-<version>.sif`. `version` is the start of the build in the time of the host.
Fields may be added; `schema` grows when a reader would have to change.

`remove-ended-versions` may remove a `kept` version after `ends_on`, a `failed` one, and
a `built` one. The current one, `last_good` and the newest of the `built` and `failed`
ones always stay. `CMD` gets the version as its last argument and prints one JSON object,
`{"count": N}`, the number of projects that use it. A version with a count above 0
stays. When one answer is missing (status not 0, more than 60 seconds, another form),
nothing at all is removed and the status is 1. Without `--apply` it only says what it
would do. `sac image prune` leaves this image alone.

### Every week

The job `workspace-image-build` runs the build on Sunday at 22:00 `Asia/Tokyo`. It is off
on every host. To turn it on, add its name to `~/.scitex/agent-container/jobs-enabled.txt`
(`*` is not enough; without that file all other jobs are on, so a new file needs `*` as
well), then:

```bash
sac dev timer install workspace-image-build --yes
```

The time is a calendar time, so systemd runs it, not the supervisor of scitex-dev. A
failure (`--alarm`), also running out of time after 4 hours, is written to the event log
of sac and told once: to the command in `SAC_IMAGE_ALARM_COMMAND` (or `--alarm-command`)
on its standard input, or else to the `lead` of `config.yaml`. For the job, set the
variable with `systemctl --user edit scitex-agent-container-workspace-image-build`.

## Sandbox / freeze workflow

Sandbox once, refresh when you want, freeze when stable:

```bash
sac image build scitex --sandbox        # one-time: writable sandbox
sac image update sandbox/ --yes         # any time: pip install --upgrade scitex[all]
sac image freeze sandbox/ candidate.sif # bake an explicit immutable SIF

# Managed timestamped artifacts already under the SAC layer store:
sac image switch 2026-0914-152140 --layer base --yes  # atomic dual-link flip
sac image rollback --layer base --yes                  # restore previous version
sac image show-snapshot -o env.json --json  # generic backend metadata
```

Build, sandbox, and freeze delegate their container operations to
[`scitex-container`](https://github.com/ywatanabe1989/scitex-container).
Switch and rollback operate on SAC's layered `sac-<layer>-<version>.sif`
store and update both stable links together. `show-snapshot` reads the generic
backend's `current.sif` layout; it does not inventory named SAC layers. Use
`image status` to inspect those layers.

## Distributing one verified artifact to a fleet

`sac image distribute` is the explicit cross-host publication primitive. It
does not build an image, discover hosts, restart agents, or promote an authority
snapshot. Name the exact local SIF, its logical layer, and every target peer:

```bash
sac image distribute ./sac-base-2026-0914-120000.sif \
  --layer base \
  --host compute-01 \
  --host compute-02 \
  --receipt ./base-distribution.json
```

Each `--host` must resolve through the `peers:` block in SAC's `config.yaml`.
There is deliberately no `--all`: the target set must be reviewable in the
invocation. Use `--dry-run --json` to resolve the source, calculate its SHA-256
and byte count, validate the peers, and print the complete plan without opening
an SSH connection or changing a file.

The destination name is content-addressed with the complete digest, for
example `sac-base-sha256-<64 hex characters>.sif`. Distribution proceeds as a
fleet transaction:

1. Inspect and remember both live-link states on every host.
2. Stream to one explicit `.incoming-distribute-<transaction>.sif` per host;
   verify its size and SHA-256 there.
3. Atomically rename every verified temporary file, then verify every final
   artifact again.
4. Only after all hosts pass, atomically switch the inner and top-level live
   links on each host and verify the published links.
5. If activation fails part-way through, restore already-switched links to the
   states captured in step 1.

No old artifact is pruned. A mismatch therefore fails closed with current
links and rollback material preserved. The JSON output and optional atomically
written `--receipt` use schema `sac.image.distribution-receipt/v1` and include
status, phases, expected digest/size, verification result, prior/current links,
remote path, and any error for each host.

## Selecting an image

SAC-owned images use a portable logical name. Each host resolves the name
through its atomically switched live link; the incarnation birth certificate
records the exact resolved artifact path and SHA-256:

```yaml
spec:
  apptainer:
    image: sac-base
```

Timestamped paths such as `sac-base-2026-0912-140710.sif` are build artifacts,
not valid source-spec declarations. They are deliberately rejected because an
artifact built on one host may never have been distributed to another.

Audit and migrate an existing spec tree before deploying this schema:

```bash
sac agents migrate-images --root ~/.scitex/agent-container/agents
sac agents migrate-images --root ~/.scitex/agent-container/agents --apply
sac agents migrate-images --root ~/.scitex/agent-container/agents --check
```

Dry-run is the default. `--apply` writes each changed spec atomically and
`--check` exits non-zero until the tree contains no managed filesystem-form
image references.

### Custom image

Set `spec.apptainer.image` in your `spec.yaml`:

```yaml
spec:
  apptainer:
    image: /srv/images/my-custom.sif
```

Or use a relative path (resolved relative to `spec.yaml`):

```yaml
spec:
  apptainer:
    image: ./my-custom.sif
```


### Switching and rolling back managed layer links

`image switch VERSION --layer LAYER --dry-run` and
`image rollback --layer LAYER --dry-run` describe arguments only. They do not inspect artifacts or live links,
select the older version, acquire a lock or establish that the plan can apply.
An unapproved activation refuses before calling the store backend. Replace
`--dry-run` with `--yes` (`-y`) to apply; combining approval and preview is refused.

Both commands accept root-level or local `--json` for the applied result. The
existing backend still validates the selected layer/version, holds its build
lock, updates both SAC live links, and preserves its link-disagreement and
failure-recovery checks. Rollback selects the immediately older artifact by
modification time and then filename, under that lock. This uses SAC's named
`sac-<layer>` store; the generic container snapshot's `current.sif` layout does
not replace it. CLI activation does not restart agents or qualify an artifact
as a working container image.
