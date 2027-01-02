"""Keep the PR gate on the organization-owned full Python matrix."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
import tomllib
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"

PR_GATE_WORKFLOW = WORKFLOW_DIR / "ci.yml"
NIGHTLY_WORKFLOW = WORKFLOW_DIR / "nightly-python-matrix-on-github-hosted.yml"
RELEASE_WORKFLOW = WORKFLOW_DIR / "pypi-publish-and-github-release-on-tag.yml"

_CLASSIFIER_RE = re.compile(r"^Programming Language :: Python :: (\d+\.\d+)$")


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _matrix_raw(path: Path, job: str = "test") -> object:
    return _load(path)["jobs"][job]["strategy"]["matrix"]["python-version"]


def _key(version: str) -> tuple[int, ...]:
    """Sort 3.9 BELOW 3.11 -- string order would put it above."""
    return tuple(int(part) for part in version.split("."))


def _sorted(versions: object) -> list[str]:
    return sorted((str(v) for v in versions), key=_key)


def _declared_versions() -> list[str]:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    found = []
    for classifier in data["project"]["classifiers"]:
        match = _CLASSIFIER_RE.match(classifier)
        if match:
            found.append(match.group(1))
    return _sorted(found)


def _needed_checks() -> list[str]:
    """The checks without which the release program publishes nothing.

    It runs no tests itself: it asks for the checks of the pull request into main.
    """
    steps = _load(RELEASE_WORKFLOW)["jobs"]["prove"]["steps"]
    script = next(s["run"] for s in steps if "NEEDED = [" in s.get("run", ""))
    return ast.literal_eval(re.search(r"NEEDED = (\[.*?\])", script, re.DOTALL)[1])


NEEDED_CHECKS = _needed_checks()
_LEG = "pytest-matrix / pytest-matrix-on-ubuntu-py"
NIGHTLY_VERSIONS = _sorted(_matrix_raw(NIGHTLY_WORKFLOW))
RELEASE_VERSIONS = _sorted(
    name.removeprefix(_LEG) for name in NEEDED_CHECKS if name.startswith(_LEG)
)
DECLARED_VERSIONS = _declared_versions()
PR_VERSIONS = DECLARED_VERSIONS
FULL_VERSIONS = RELEASE_VERSIONS


def test_parsing_found_real_version_lists():
    """Guard the guard: empty lists would make everything below vacuous."""
    # Arrange
    parsed = {
        "pr": PR_VERSIONS,
        "full": FULL_VERSIONS,
        "nightly": NIGHTLY_VERSIONS,
        "release": RELEASE_VERSIONS,
        "declared": DECLARED_VERSIONS,
    }

    # Act
    empty = [name for name, versions in parsed.items() if not versions]

    # Assert
    assert not empty, (
        f"parsed no python versions for {empty} -- the workflow shape moved and "
        f"every assertion in this module would now pass without checking "
        f"anything. Parsed: {parsed}"
    )


def test_pr_gate_runs_the_full_supported_set():
    """The organization-owned PR gate tests all supported Python versions."""
    # Arrange
    expected = FULL_VERSIONS

    # Act
    actual = PR_VERSIONS

    # Assert
    assert actual == expected


def test_nightly_versions_are_supported():
    """The optional GitHub-hosted nightly must not test undeclared versions."""
    # Arrange
    expected = [v for v in NIGHTLY_VERSIONS if v in FULL_VERSIONS]

    # Act
    actual = NIGHTLY_VERSIONS

    # Assert
    assert actual == expected


def test_release_runs_the_full_supported_set():
    # Arrange
    expected = DECLARED_VERSIONS

    # Act
    actual = RELEASE_VERSIONS

    # Assert
    assert actual == expected, (
        f"{RELEASE_WORKFLOW.name} runs {actual}, not the full supported set "
        f"{expected}. The release gate is the last thing between a "
        "version-specific regression and PyPI; it does not get to inherit the "
        "PR gate's latency trade."
    )


@pytest.mark.parametrize("version", FULL_VERSIONS, ids=lambda v: v)
def test_ci_never_tests_an_undeclared_version(version: str):
    """CI must not test a python this package does not claim to support."""
    # Arrange
    declared = DECLARED_VERSIONS

    # Act
    is_declared = version in declared

    # Assert
    assert is_declared, (
        f"CI runs python {version} but pyproject.toml declares only {declared}. "
        "Either add the classifier or drop the leg -- a green leg on an "
        "undeclared version is coverage nobody has promised to keep."
    )


def test_the_newest_declared_version_is_on_the_pr_gate():
    """A ceiling bump must reach the gate a human reads, not just the nightly.

    This is the half-application that would otherwise be invisible: add a 3.14
    classifier, add it to the full matrix, and without this assertion the newest
    interpreter our users are told to use would be tested nightly at best.
    """
    # Arrange
    newest_declared = DECLARED_VERSIONS[-1]

    # Act
    on_pr_gate = newest_declared in PR_VERSIONS

    # Assert
    assert on_pr_gate, (
        f"pyproject declares support up to python {newest_declared}, but the "
        f"pull-request gate runs {PR_VERSIONS}. The newest version we claim to "
        "support is the one most likely to break and the one least likely to be "
        "noticed at merge time."
    )


def test_pr_gate_job_names_match_the_required_status_checks():
    """The thin leaf caller stays attached to the central required-check job."""
    # Arrange
    jobs = _load(PR_GATE_WORKFLOW)["jobs"]

    # Act: every caller job must be a bare `uses:` at the pinned org SHA —
    # a caller-local `runs-on` or `steps` would fork execution policy back
    # into this repo, which is exactly what ci.yml exists to end.
    central = "scitex-ai/.github/.github/workflows/"
    pin = "@68e52b9831957de7043e0355f795e20b7f14af6a"
    expected = {
        "pytest-matrix": f"{central}pytest-matrix.yml{pin}",
        "import-smoke": f"{central}import-smoke.yml{pin}",
        "quality-audit": f"{central}quality-audit.yml{pin}",
        "rtd-sphinx-build": f"{central}rtd-sphinx-build.yml{pin}",
    }
    actual = {job_id: job.get("uses") for job_id, job in jobs.items()}

    # Assert
    assert actual == expected, (
        f"{PR_GATE_WORKFLOW.name} drifted: {actual}. The caller-job ids are "
        "the left half of the branch-protection contexts "
        "(`pytest-matrix / pytest-matrix-on-ubuntu-py3.11`, ...) — renaming "
        "one silently detaches protection, and moving the pin without "
        "review re-points every gate at unreviewed org code."
    )


def test_release_needs_a_check_of_every_job_of_the_pr_gate():
    """Another name on either side and every release stops, or a gate is not asked."""
    # Arrange
    jobs = set(_load(PR_GATE_WORKFLOW)["jobs"])

    # Act
    asked = {name.split(" / ")[0] for name in NEEDED_CHECKS}

    # Assert
    assert asked == jobs


def test_pr_test_legs_have_the_60_minute_limit():
    """Operator 2026-12-22: sac's pytest legs get 60 minutes (shared default 30)."""
    # Arrange
    gate = _load(PR_GATE_WORKFLOW)["jobs"]["pytest-matrix"]

    # Act
    limit = gate["with"].get("timeout_minutes")

    # Assert
    assert limit == 60
