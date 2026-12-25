---
description: |
  [TOPIC] Build and deliver SAC Apptainer images
  [DETAILS] Build from the installed package source and immutable Hermes pin, verify the timestamped SIF before distribution, and restart consumers through the lifecycle preflight.
tags: [scitex-agent-container-image-build]
---

# Image builds

Use when a runtime change must reach the code inside Apptainer. A host package
upgrade alone does not replace the Python code baked into an existing SIF.

## Source authority

Recipes ship in `src/scitex_agent_container/containers/`. The CLI selects
`apptainer-base.def`, `apptainer-scitex.def`, or `apptainer-proxy.def` through
`cli_pkg/image_group.py`; editing an unrelated host recipe does not change this
selection.

`cli_pkg/_image_source_build.py` checks package provenance and stages a copy of
the installed SAC source beside the recipe. `%files` copies this source into the
image, where it is installed locally. The build does not silently substitute
GitHub's current `develop` tip for the selected SAC source.

Hermes is a separate staged package. `cli_pkg/_hermes_source.py` resolves
`HERMES_COMMIT`, an immutable full Git commit, from `HERMES_REPOSITORY`.
`SAC_HERMES_SOURCE_DIR` may provide a local source repository, but it must contain
the declared commit. The recipe checks the pin before installation. Keep the
pin consistent with `[tool.scitex-agent-container.hermes-harness]` in
`pyproject.toml`, the recipe assertion/label, and `spartan-sif-bake.sh`.

## Build

```bash
sac image build --help
sac image build base --dry-run
sac image build base --yes
# The scitex layer requires an existing base image.
sac image build scitex --yes
```

Artifacts live under the configured SAC containers directory. The CLI creates
`<containers>/sac-<layer>/build-context/` for staged inputs and delegates to
scitex-container for the build. A successful build produces a timestamped SIF
and atomically updates the stable boot symlink; a failed build preserves the
previous image. Inspect the resolved symlink and resulting image, rather than
assuming a build succeeded from the command's launch message.

Builds use low CPU/IO priority by default. `--no-nice` disables that demotion;
use it only on a host assigned for builds. Check disk capacity on the build and
recipient hosts before transferring multi-GB images. Keep large artifacts and
runtime state outside the configuration Git repository, using configured paths
or symlinks.

`--reproducible` captures the package versions, writes a pinned recipe, rebuilds,
and compares environment identity. This is not a claim of byte-identical SIF
files. `--skip-verify` captures inputs without proving the second build.

## Workspace image for SciTeX Hub

`sac image build workspace` builds `scitex-workspace`, the image that customers
of SciTeX Hub get in the Workspace console. It is not an agent image: it starts
from the official Python image, not from `:base`, and holds no agent program, no
SAC and no key.

| File in `containers/` | What it decides |
|-----------------------|-----------------|
| `workspace/requirements.txt` | Python packages, with the lowest version allowed |
| `workspace/left-out.txt` | Packages that must never be in it, with the reason |
| `workspace/check_image.py` | Stops the build when one of the two is not met |
| `workspace/try-image.sh` | Stops the build when a t-test or Tukey's test gives another p-value than scipy, an entry point of the Hub is missing, or scitex-writer cannot make a PDF of a new paper |
| `parts/` | TeX, Japanese fonts and repeated downloads, shared with the agent images |

Beside `scitex-workspace-<version>.sif` the build writes
`scitex-workspace-<version>.packages.json` (Python and Debian packages with
versions, to show to the customer) and `scitex-workspace-<version>.sif.sha256`.

A package that is not on PyPI yet can be tried with
`--trial-source 'NAME @ git+https://...@TAG'`. The lowest versions still apply,
the image is named `scitex-workspace-trial` and never replaces the real one.

The build looks for secrets and own names itself (see below) and publishes nothing when
it finds one. A good image is `built`, not yet current:

```bash
sac image list-versions                         # --json: the file the Hub reads
sac image set-verdict VERSION --passed       # current; the one before: 30 days more
sac image set-verdict VERSION --failed WHY   # was it current: the one before comes back
sac image remove-ended-versions --in-use-command CMD   # --apply removes
```

The form of the list, the rules of the removal and the weekly job
`workspace-image-build` (off by default) are in `docs/images.md`.

## Check an image before giving it to others

```bash
sac image verify-no-secrets scitex-workspace.sif          # or a sandbox folder
sac image verify-no-secrets scitex-workspace.sif --json
```

It reads every file, also those only root may open, and runs nothing of the
image. It looks for keys and tokens, files that usually hold them, git
histories, secrets in the environment, private packages and own addresses, and
prints paths, never the text it found. Exit status: 0 clean, 1 found, 3 could not
check everything. Status 3 is not "clean".

Own addresses inside installed packages count, too. `--internal` leaves them
out: only for an image that stays with you.

Names of private packages and own addresses are not in this public package. The
command reads them from `~/.scitex/agent-container/image-own-names.yaml`
(`--own-list` for another file) and gives status 3 without it, unless
`--no-own-list` says that only keys and tokens matter:

```yaml
private_packages: [name-of-a-package]
private_text: ['db\.example\.org']   # regular expressions
```

Test keys and examples inside packages of other projects are counted apart, each
with the reason; `--json` lists them.

## Verify and distribute

1. Verify the built SAC version and expected Hermes source inside the actual
   SIF without overlay overrides. Use the recipe's symbol/pin checks and the
   build log; compare expected source hashes when deploying a runtime repair.
2. Select recipient hosts through scitex-dev's `24_host-registry` skill and
   check their free space. Use the configured SSH route and image destination,
   never a copied inventory or an assumed default path.
3. Transfer to a temporary destination, verify the checksum, then publish the
   versioned image and update boot symlinks atomically. Preserve the prior image
   for rollback; do not overwrite an image used by live processes in place.
4. Upgrade host SAC code and restart active listen services so host controls
   use the same release. Restart only the selected running consumers through
   SAC's normal successor preflight. Preserve explicit operator exclusions.
5. Verify the new processes use the intended image and home backing. For Hermes,
   check main and judge access, then run the isolated Say Hi acceptance check
   from `48_model-availability.md` without replacing standing goals.

An interim directory-overlay code repair can mask a subsequently rebuilt base
image. Remove only the exact previously deployed override after verifying that
the new image contains the tested fix; retain backups and receipts. Do not
remove unrelated overlay contents or change the active home backing.

## When to rebuild

An image keeps the package versions of its build day. Check regularly, on each
host that runs agents:

```bash
sac image list-outdated          # every image named by an agent definition
sac image list-outdated base     # one layer, or the path of an image file
sac image list-outdated --json   # for scripts
```

The command reads the SciTeX packages inside each image and compares them with
PyPI. It also compares the image each running agent was started with, from the
record of its start (ADR-0028), with the one its definition names now. It
changes nothing. Exit status: 0 all current, 1 something is old, 2 wrong use, 3
nothing old found but an image, a definition, a running agent or PyPI could not
be read. Status 3 is not "current". `ahead` means newer than PyPI, as for a
build from source. Definitions of other hosts are counted in one line and do
not change the status: run the command there too. Run it on the host itself;
inside a container the running agents cannot be seen, which gives status 3.

- Rebuild when the check reports old packages.
- An agent takes a new image only at its next start. Until then the check says
  `running NAME on OLD, its definition names NEW` and gives status 1.
- Name the dated image file in `spec.apptainer.image`, not a moving link.
  Exception: for images in SAC's own store the spec must hold the logical name
  (`sac-base`); a file path there is refused (ADR-0028). That name follows a
  link, which `sac image switch` moves, so look up the dated file with
  `sac image status`.

## When builds are unavailable

Check actual Apptainer/user-namespace capabilities. A missing build privilege
is a deployment limitation, not evidence that the host's package upgrade has
changed the image. An explicit package-source bind or a narrowly verified
overlay repair can be a temporary deployment mechanism, but dependency and
Python-version compatibility must be checked against the image. Record the
interim mechanism and remove it after a qualified image replaces it.

Source evidence: `cli_pkg/image_group.py`, `cli_pkg/_image_source_build.py`,
`cli_pkg/_image_repro_build.py`, `cli_pkg/_hermes_source.py`, and
`containers/apptainer-base.def`. Pin/provenance regressions live in
`tests/integration/test_apptainer_base_def_hermes.py` and the image-build tests.
