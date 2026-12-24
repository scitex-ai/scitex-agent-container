"""Build the image that customers of SciTeX Hub get in the Workspace console.

``sac image build workspace`` differs from the agent layers: the recipe takes
nothing from sac except the text files next to it, so no source tree is staged
and the image has its own name, ``scitex-workspace``. Two files are written
beside it, for whoever hands the image out::

    scitex-workspace-<version>.sif
    scitex-workspace-<version>.packages.json   what is in it, with versions
    scitex-workspace-<version>.sif.sha256      for sha256sum --check
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from .._drift import versions as _versions
from . import _image_source_build
from ._image_build_lock import image_build_lock

LAYER = "workspace"
RECIPE = "apptainer-workspace.def"
IMAGE_NAME = "scitex-workspace"
TRIAL_IMAGE_NAME = "scitex-workspace-trial"
#: Folders the recipe copies in, relative to it.
_SHARED = ("parts", "workspace")
_TRIAL_SOURCES = "trial-sources.txt"

# Runs in the image. Isolated (-I), so nothing from outside is listed.
_LIST_CONTENTS = """
import json, platform, subprocess
from importlib.metadata import distributions
found = {}
for d in distributions():
    if d.metadata["Name"]:
        found.setdefault(d.metadata["Name"], d.version)
debian = subprocess.run(
    ["dpkg-query", "-W", "-f=${Package}\\t${Version}\\n"],
    check=True, capture_output=True, text=True,
).stdout
print(json.dumps({
    "python_version": platform.python_version(),
    "python": [{"name": n, "version": v} for n, v in sorted(found.items(), key=lambda r: r[0].lower())],
    "debian": [dict(zip(("name", "version"), line.split("\\t"))) for line in debian.splitlines()],
}))
"""


class ImageContentsUnreadable(RuntimeError):
    """The new image did not say which packages it has."""


def image_name(trial_sources: tuple[str, ...]) -> str:
    """A trial never takes the place of the image that customers get."""
    return TRIAL_IMAGE_NAME if trial_sources else IMAGE_NAME


def stage(recipes_dir: Path, context: Path, trial_sources: tuple[str, ...]) -> Path:
    """Put the recipe and the files it copies into *context*; return the recipe."""
    if context.exists():
        shutil.rmtree(context)
    context.mkdir(parents=True)
    for name in _SHARED:
        shutil.copytree(
            recipes_dir / name,
            context / name,
            ignore=shutil.ignore_patterns("__pycache__", ".*"),
        )
    (context / LAYER / _TRIAL_SOURCES).write_text(
        "".join(f"{source}\n" for source in trial_sources), encoding="utf-8"
    )
    return Path(shutil.copy2(recipes_dir / RECIPE, context / RECIPE))


def write_release_files(sif: Path) -> tuple[Path, Path]:
    """Write the package list and the checksum of *sif* beside it."""
    done = _versions._apptainer_exec(
        sif, ["/usr/local/bin/python", "-I", "-c", _LIST_CONTENTS], timeout=300
    )
    if done is None or done.returncode != 0:
        why = done.stderr.strip()[-300:] if done else "apptainer gave no answer"
        raise ImageContentsUnreadable(f"no package list from {sif}: {why}")
    with sif.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    contents = {
        "image": sif.stem,
        "sha256": digest,
        "size_bytes": sif.stat().st_size,
        **json.loads(done.stdout),
    }
    packages = sif.with_suffix(".packages.json")
    packages.write_text(
        json.dumps(contents, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    checksum = sif.with_name(f"{sif.name}.sha256")
    checksum.write_text(f"{digest}  {sif.name}\n", encoding="utf-8")
    return packages, checksum


def build(
    *,
    recipes_dir: Path,
    output_dir: Path,
    trial_sources: tuple[str, ...] = (),
    sandbox: bool = False,
) -> Path:
    """Build the image; return the new file (not the link that names the newest)."""
    name = image_name(trial_sources)
    folder = output_dir / name
    with image_build_lock(folder, layer=name):
        context = folder / "build-context"
        recipe = stage(recipes_dir, context, trial_sources)
        built = Path(
            _image_source_build._container_build(
                def_path=recipe,
                output_dir=output_dir,
                cwd=context,
                image_name=name,
                sandbox=sandbox,
                force=True,
            )
        )
        if not sandbox:
            write_release_files(built)
        return built


__all__ = [
    "IMAGE_NAME",
    "LAYER",
    "RECIPE",
    "TRIAL_IMAGE_NAME",
    "ImageContentsUnreadable",
    "build",
    "image_name",
    "stage",
    "write_release_files",
]
