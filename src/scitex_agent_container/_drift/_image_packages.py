"""Which images hold old SciTeX packages, and which agents name those images.

The outside world enters :func:`check_images` through its parameters: the
images to look at, a reader for the packages inside one image, and a source
for the latest versions.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping

from ._pypi_latest import NoAnswer, Release, ask_latest
from .versions import DEFAULT_VENV, _apptainer_exec, _canonical, is_scitex_package

OLD, AHEAD, CURRENT, UNKNOWN = "old", "ahead", "current", "unknown"
UNREADABLE = "unreadable"

# Family members that carry another name and are not in scitex-dev's registry.
_ALSO_FAMILY = frozenset({"claude-code-telegrammer"})

_LIST_PACKAGES = (
    "import json, sys; from importlib.metadata import distributions; "
    "sys.stdout.write(json.dumps("
    "[[d.metadata['Name'], d.version] for d in distributions()]))"
)


class ImageUnreadable(RuntimeError):
    """The packages of an image could not be read; the text says why."""


@dataclass
class ImageUse:
    """One image, the names it is known by, and the agents that name it."""

    image: str
    path: Path | None = None
    names: list[str] = field(default_factory=list)
    agents: list[str] = field(default_factory=list)
    problem: str = ""


@dataclass(frozen=True)
class PackageRow:
    name: str
    installed: str
    latest: str | None
    released: str | None
    state: str
    reason: str = ""


@dataclass
class ImageReport:
    image: str
    names: list[str]
    agents: list[str]
    state: str
    packages_checked: int = 0
    packages: list[PackageRow] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# images named by agent definitions
# ---------------------------------------------------------------------------
def locate_image(reference: str) -> tuple[Path | None, str]:
    """``(file, "")`` for an image on this host, else ``(None, why not)``.

    Follows the launch path (``runtimes._apptainer_build.resolve_sif``) but
    never builds or downloads anything.
    """
    from ..runtimes._apptainer_image_ref import managed_image_path

    managed = managed_image_path(reference)
    path = managed if managed is not None else Path(reference).expanduser()
    try:
        target = path.resolve(strict=True)
    except OSError:
        if managed is None and not reference.endswith(".sif"):
            return None, "no image file on this host; fetched when the agent starts"
        return None, f"no such image: {path}"
    if target.is_file() or (target / ".singularity.d").is_dir():
        return target, ""
    return None, f"not an image: {target}"


def load_definitions() -> tuple[list[tuple[str, object]], dict[str, str]]:
    """``(definitions, {agent: why its definition could not be read})``."""
    from ..config import load_config, resolve_config
    from ..config._resolve import enumerate_agent_names

    loaded: list[tuple[str, object]] = []
    failed: dict[str, str] = {}
    for name in enumerate_agent_names():
        if name.startswith("_"):  # templates and groups, not agents
            continue
        try:
            loaded.append((name, load_config(resolve_config(name))))
        except Exception as exc:  # stx-allow: fallback (reason: one broken definition must not hide the other images; it is returned by name, printed on stderr and in the JSON by `sac image list-outdated`, and gives exit status 3)
            failed[name] = " ".join((str(exc) or type(exc).__name__).split())[:400]
    return loaded, failed


def _pinned_elsewhere(config: object) -> str:
    """The host an agent is pinned to when that is another one, else ``""``."""
    from .._reconcile._pass import _declared_host_is_local

    if _declared_host_is_local(config) is False:
        return str(config.hosts_spec.host)
    return ""


def split_by_host(
    definitions: Iterable[tuple[str, object]],
    *,
    pinned_elsewhere: Callable[[object], str] = _pinned_elsewhere,
) -> tuple[list[tuple[str, object]], dict[str, list[str]]]:
    """``(definitions for this host, {other host: its agents})``.

    The same image name is another file on another host, so this host cannot
    answer for those agents.
    """
    here: list[tuple[str, object]] = []
    elsewhere: dict[str, list[str]] = {}
    for agent, config in definitions:
        host = pinned_elsewhere(config)
        if host:
            elsewhere.setdefault(host, []).append(agent)
        else:
            here.append((agent, config))
    return here, dict(sorted(elsewhere.items()))


def images_of_agents(definitions: Iterable[tuple[str, object]]) -> list[ImageUse]:
    """The distinct images of ``definitions``; two names of one file are one image."""
    uses: dict[str, ImageUse] = {}
    for agent, config in definitions:
        apptainer = getattr(config, "apptainer", None)
        def_file = getattr(apptainer, "def_file", "") or ""
        named = getattr(apptainer, "image", "") or getattr(config, "image", "") or ""
        reference = (def_file or named).strip()
        path: Path | None = None
        if def_file:
            image, problem = def_file, "built from this recipe when the agent starts"
        elif not reference:
            image, problem = "(none)", "the definition names no image"
        else:
            path, problem = locate_image(reference)
            image = str(path) if path else reference
        use = uses.setdefault(image, ImageUse(image, path, problem=problem))
        if reference and reference not in use.names:
            use.names.append(reference)
        use.agents.append(agent)
    return [uses[key] for key in sorted(uses)]


def images_by_name(
    references: Iterable[str], known: Iterable[ImageUse]
) -> list[ImageUse]:
    """The images a user named, with the agents that ``known`` lists for them.

    A layer name (``base``) means the image sac starts for it. Raises
    ``ValueError`` for a word that is neither a layer nor a path.
    """
    from ..runtimes._apptainer_image_ref import MANAGED_IMAGES

    agents = {use.path: use.agents for use in known if use.path}
    uses: dict[str, ImageUse] = {}
    for given in references:
        reference = f"sac-{given}" if f"sac-{given}" in MANAGED_IMAGES else given
        looks_like_path = "/" in given or given.endswith(".sif") or Path(given).exists()
        if reference not in MANAGED_IMAGES and not looks_like_path:
            layers = ", ".join(sorted(n.removeprefix("sac-") for n in MANAGED_IMAGES))
            raise ValueError(
                f"{given!r} is neither an image file nor a layer ({layers})"
            )
        path, problem = locate_image(reference)
        if path is None and reference not in MANAGED_IMAGES:
            problem = f"no such image: {given}"
        image = str(path) if path else given
        use = uses.setdefault(
            image,
            ImageUse(image, path, agents=list(agents.get(path, [])), problem=problem),
        )
        if given not in use.names:
            use.names.append(given)
    return list(uses.values())


# ---------------------------------------------------------------------------
# packages inside one image
# ---------------------------------------------------------------------------
def read_image_packages(path: Path) -> dict[str, str]:
    """``{package: version}`` of the Python environment inside an image."""
    done = _apptainer_exec(
        path, [f"{DEFAULT_VENV}/bin/python", "-I", "-c", _LIST_PACKAGES]
    )
    if done is None:
        raise ImageUnreadable("apptainer is missing or did not answer in time")
    if done.returncode != 0:
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        why = lines[-1].strip()[:300] if lines else "no message"
        raise ImageUnreadable(f"apptainer exit status {done.returncode}: {why}")
    try:
        rows = [(name, version) for name, version in json.loads(done.stdout)]
    except (ValueError, TypeError) as exc:
        raise ImageUnreadable("the image gave no package list") from exc
    packages: dict[str, str] = {}
    for name, version in rows:
        if name and version:
            # Python imports the first of two copies, so that one counts.
            packages.setdefault(_canonical(name), str(version))
    return packages


def family_names() -> frozenset[str]:
    """PyPI names in scitex-dev's registry, which is known to be incomplete."""
    from scitex_dev import ECOSYSTEM

    listed = {_canonical(row.get("pypi_name") or "") for row in ECOSYSTEM.values()}
    return frozenset(listed - {""}) | _ALSO_FAMILY


# ---------------------------------------------------------------------------
# comparison
# ---------------------------------------------------------------------------
def compare_package(
    name: str, installed: str, answer: Release | NoAnswer
) -> PackageRow:
    from packaging.version import InvalidVersion, Version

    if isinstance(answer, NoAnswer):
        return PackageRow(name, installed, None, None, UNKNOWN, answer.reason)
    try:
        here, latest = Version(installed), Version(answer.version)
    except InvalidVersion as exc:
        state, reason = UNKNOWN, str(exc)
    else:
        state = OLD if here < latest else AHEAD if here > latest else CURRENT
        reason = ""
    released = answer.released or None
    return PackageRow(name, installed, answer.version, released, state, reason)


def _image_state(rows: list[PackageRow]) -> str:
    states = {row.state for row in rows}
    return OLD if OLD in states else UNKNOWN if UNKNOWN in states else CURRENT


def check_images(
    uses: Iterable[ImageUse],
    *,
    read_packages: Callable[[Path], Mapping[str, str]] = read_image_packages,
    latest_of: Callable[
        [Iterable[str]], Mapping[str, Release | NoAnswer]
    ] = ask_latest,
    family: Iterable[str] | None = None,
    progress: Callable[[str], None] = lambda text: None,
) -> list[ImageReport]:
    """Compare every image with the latest releases; ask each package once."""
    listed = frozenset(family_names() if family is None else family)
    reports: list[ImageReport] = []
    installed: list[dict[str, str]] = []
    for use in uses:
        report = ImageReport(use.image, use.names, use.agents, UNREADABLE)
        report.reason = use.problem
        packages: dict[str, str] = {}
        if use.path is not None:
            progress(f"reading {use.path}")
            try:
                packages = {
                    name: version
                    for name, version in sorted(read_packages(use.path).items())
                    if name in listed or is_scitex_package(name)
                }
                if not packages:
                    report.reason = "no SciTeX package found in this image"
            except ImageUnreadable as exc:
                report.reason = str(exc)
        reports.append(report)
        installed.append(packages)

    wanted = {name for packages in installed for name in packages}
    if wanted:
        progress(f"asking PyPI for {len(wanted)} packages")
    latest = latest_of(wanted) if wanted else {}
    for report, packages in zip(reports, installed):
        if not packages:
            continue
        rows = [
            compare_package(name, version, latest.get(name, NoAnswer("not asked")))
            for name, version in packages.items()
        ]
        report.packages_checked = len(rows)
        report.packages = [row for row in rows if row.state != CURRENT]
        report.state = _image_state(rows)
    return reports


__all__ = [
    "AHEAD",
    "CURRENT",
    "ImageReport",
    "ImageUnreadable",
    "ImageUse",
    "OLD",
    "PackageRow",
    "UNKNOWN",
    "UNREADABLE",
    "check_images",
    "compare_package",
    "family_names",
    "images_by_name",
    "images_of_agents",
    "load_definitions",
    "locate_image",
    "read_image_packages",
    "split_by_host",
]
