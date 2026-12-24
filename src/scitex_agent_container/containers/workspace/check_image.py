# stx-allow-file: STX-S001  (reason: runs inside an image build, no data inputs or outputs)
"""Stop the build of the Workspace image when it is not what was promised.

Runs in the image as ``python check_image.py REQUIREMENTS LEFT_OUT`` with the
packages installed. Prints every problem and exits 1 when there is one.
"""

from __future__ import annotations

import importlib.metadata as md
import re
import shutil
import sys
from pathlib import Path

import scitex_logging as slogging
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

log = slogging.getLogger(__name__)

#: Agent programs, by the command that starts them.
AGENT_COMMANDS = (
    "agents",
    "claude",
    "claude-code-telegrammer",
    "codex",
    "gemini",
    "hermes",
    "newb",
    "opencode",
    "sac",
    "scitex-agent-container",
)
#: What SciTeX Hub calls in the image.
HUB_COMMANDS = (
    "bash",
    "bibtex",
    "csv2latex",
    "git",
    "id",
    "jupyter",
    "jupyter-lab",
    "latexdiff",
    "latexmk",
    "parallel",
    "pdflatex",
    "pip",
    "pip3",
    "printf",
    "python",
    "python3",
    "scitex",
    "scitex-dev",
    "sed",
    "sh",
    "texcount",
    "tr",
    "xelatex",
    "xlsx2csv",
    "yq",
)


def entries(text: str) -> list[str]:
    """The lines of a list file without comments."""
    lines = (re.sub(r"(^|\s)#.*", "", line).strip() for line in text.splitlines())
    return [line for line in lines if line]


def installed_versions(distributions=md.distributions) -> dict[str, str]:
    return {
        canonicalize_name(dist.metadata["Name"]): dist.version
        for dist in distributions()
        if dist.metadata["Name"]
    }


def _unmet(need: Requirement, installed: dict[str, str]) -> str:
    """What is installed instead, or ``""`` when *need* is met."""
    have = installed.get(canonicalize_name(need.name))
    if have is None:
        return "nothing"
    return "" if need.specifier.contains(have, prereleases=True) else have


def too_old(requirements: list[str], installed: dict[str, str]) -> list[str]:
    """Requirements that the installed versions do not meet."""
    found = {line: _unmet(Requirement(line), installed) for line in requirements}
    return [f"{line}: installed is {have}" for line, have in found.items() if have]


def not_left_out(names: list[str], installed: dict[str, str]) -> list[str]:
    """Packages that must not be here and are."""
    found = sorted({canonicalize_name(name) for name in names} & set(installed))
    return [f"{name} {installed[name]} must not be in this image" for name in found]


def agent_commands(which=shutil.which) -> list[str]:
    paths = {name: which(name) for name in AGENT_COMMANDS}
    return [f"agent program {name} at {path}" for name, path in paths.items() if path]


def unmet_dependencies(
    left_out: list[str], installed: dict[str, str], distributions=md.distributions
) -> list[str]:
    """What ``pip check`` reports, except for the packages left out on purpose."""
    expected = {canonicalize_name(name) for name in left_out}
    problems = set()
    for dist in distributions():
        for line in dist.requires or ():
            need = Requirement(line)
            if canonicalize_name(need.name) in expected:
                continue
            if need.marker and not need.marker.evaluate({"extra": ""}):
                continue
            have = _unmet(need, installed)
            if have:
                owner = dist.metadata["Name"]
                problems.add(f"{owner} needs {line}: installed is {have}")
    return sorted(problems)


def missing_commands(which=shutil.which) -> list[str]:
    return [f"no command {name}" for name in HUB_COMMANDS if not which(name)]


def main(argv: list[str]) -> int:
    requirements, left_out = (
        entries(Path(path).read_text(encoding="utf-8")) for path in argv
    )
    installed = installed_versions()
    problems = [
        *too_old(requirements, installed),
        *not_left_out(left_out, installed),
        *agent_commands(),
        *unmet_dependencies(left_out, installed),
        *missing_commands(),
    ]
    for problem in problems:
        log.error(problem)
    if not problems:
        log.info("OK: %d packages, promised versions, no agent", len(installed))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
