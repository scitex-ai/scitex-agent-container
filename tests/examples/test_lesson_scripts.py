"""Regression tests for ``examples/*.sh`` lesson scripts.

Three guarantees per script:

1. **Parseable** — ``bash -n <file>`` succeeds.
2. **Read-only safe** — without ``--apply`` every script exits 0 under a
   throwaway ``HOME`` (so failure of CLI lookups falls through ``|| true``
   guards rather than crashing).
3. **No stale CLI surface** — none of the scripts reference legacy
   command names, runtime flags, dockerfile paths, flat SIF layout, or
   "cross-runtime" claims. This is the regression guard for future
   CLI moves: rename a verb and at least one test here flips red.

``00_run_all.sh`` is parsed and lint-checked but not executed (it is
just an orchestrator that loops over its siblings).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

LESSONS_DIR = Path(__file__).resolve().parents[2] / "examples"

# Numbered lesson scripts (01..15) — safe to invoke without --apply.
NUMBERED_SCRIPTS = [
    p for p in sorted(LESSONS_DIR.glob("[01][0-9]_*.sh")) if p.name != "00_run_all.sh"
]

# Every .sh in the examples directory, including the 00 orchestrator.
ALL_SCRIPTS = sorted(LESSONS_DIR.glob("*.sh"))

# Substrings that must never appear in any tutorial script: legacy CLI
# names, dropped runtime flags, dockerfile-era recipe filenames, and
# the old flat SIF naming.
STALE_PATTERNS = (
    "sac agent ",  # singular -> plural ('agents')
    "sac account ",  # account (singular) -> accounts (top-level plural)
    "runtime: docker",  # docker dropped 2026-05-13
    "runtime: podman",  # podman dropped 2026-05-13
    "--runtime docker",  # --runtime flag dropped
    "--runtime podman",
    "Dockerfile.base",  # only apptainer-{base,scitex}.def remain
    "Dockerfile.scitex",
    "scitex-agent-container-scitex.sif",  # flat layout -> sac-scitex/...
    "scitex-agent-container-base.sif",
    "scitex-agent-container-scitex.sandbox",
    "cross-runtime",  # apptainer-only since 2026-05-13
)


# ---------------------------------------------------------------------------
# Reusable per-script bodies — also imported by the per-lesson stubs under
# ``tests/examples/test_<NN>_<basename>.py`` so each lesson satisfies PS-303
# (one tests/examples/test_<n>.py per examples/<n>.sh) without duplicating
# the underlying check logic.
# ---------------------------------------------------------------------------


def _probe_parses(script: Path) -> subprocess.CompletedProcess:
    """Run ``bash -n`` and return the completed process for inspection."""
    return subprocess.run(
        ["bash", "-n", str(script)],
        capture_output=True,
        text=True,
        timeout=30,
    )


def _probe_runs_readonly(script: Path, tmp_path: Path) -> subprocess.CompletedProcess:
    """Execute the script under a tmp ``HOME`` and return the result."""
    env = {
        "HOME": str(tmp_path),
        "PATH": os.environ.get("PATH", ""),
        # Preserve TERM so coloured-output libs don't crash on missing tty.
        "TERM": os.environ.get("TERM", "dumb"),
        # Carry the suite's unreachable store DSN across the scrubbed env.
        # Without it the lesson scripts' `sac agents list` / `sac agents tail`
        # fell through to sac's fleet default and dialled the LIVE pooler
        # scitex-primary:55432 as <user>__cli (measured 2026-11-19).
        "SCITEX_STORE_DSN": os.environ["SCITEX_STORE_DSN"],
        # And its order to ask no other machine: without it `sac agents list`
        # signs in to every machine of the built-in host list.
        "SAC_AGENTS_LIST_NO_FANOUT": os.environ["SAC_AGENTS_LIST_NO_FANOUT"],
    }
    return subprocess.run(
        ["bash", str(script)],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        cwd=str(tmp_path),
    )


def _probe_stale_cli_offenders(script: Path) -> list[str]:
    """Return the list of stale-CLI substrings present in the script."""
    text = script.read_text()
    return [pat for pat in STALE_PATTERNS if pat in text]


def _script_parses(script: Path) -> None:
    """``bash -n`` must accept the script."""
    result = _probe_parses(script)
    assert result.returncode == 0, f"bash -n failed for {script.name}:\n{result.stderr}"


def _script_runs_readonly(script: Path, tmp_path: Path) -> None:
    """Running the script without --apply must exit 0 under a tmp HOME."""
    result = _probe_runs_readonly(script, tmp_path)
    assert result.returncode == 0, (
        f"{script.name} exited {result.returncode}\n"
        f"--- stdout ---\n{result.stdout}\n"
        f"--- stderr ---\n{result.stderr}"
    )


def _script_has_no_stale_cli(script: Path) -> None:
    """No tutorial script may reference legacy CLI surface."""
    offenders = _probe_stale_cli_offenders(script)
    assert not offenders, f"{script.name} contains stale CLI strings: {offenders}"


# ---------------------------------------------------------------------------
# 1. parse check
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("script", ALL_SCRIPTS, ids=lambda p: p.name)
def test_each_lesson_script_parses_under_bash_n(script: Path) -> None:
    """``bash -n`` must accept every tutorial script."""
    # Arrange
    target = script
    # Act
    result = _probe_parses(target)
    # Assert
    assert result.returncode == 0, f"bash -n failed for {target.name}:\n{result.stderr}"


# ---------------------------------------------------------------------------
# 2. read-only execution
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("script", NUMBERED_SCRIPTS, ids=lambda p: p.name)
def test_each_lesson_script_runs_readonly_under_tmp_home(
    script: Path, tmp_path: Path
) -> None:
    """Running a script without --apply must exit 0 under a tmp HOME.

    Scripts perform only dry-run / status calls (``sac image list``,
    ``sac agents list``, echo statements). Where they invoke sac
    subcommands they tolerate failure via ``|| true``.
    """
    # Arrange
    target = script
    # Act
    result = _probe_runs_readonly(target, tmp_path)
    # Assert
    assert result.returncode == 0, (
        f"{target.name} exited {result.returncode}\n"
        f"--- stdout ---\n{result.stdout}\n"
        f"--- stderr ---\n{result.stderr}"
    )


# ---------------------------------------------------------------------------
# 3. stale-CLI lint
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("script", ALL_SCRIPTS, ids=lambda p: p.name)
def test_each_lesson_script_has_no_stale_cli_strings(script: Path) -> None:
    """No tutorial script may reference legacy CLI surface."""
    # Arrange
    target = script
    # Act
    offenders = _probe_stale_cli_offenders(target)
    # Assert
    assert not offenders, f"{target.name} contains stale CLI strings: {offenders}"


def test_no_lesson_script_mentions_bare_LOCAL_label() -> None:
    """The old ``LOCAL`` location label has been replaced by
    ``host@host-workdir:container-workdir``. No tutorial script should
    advertise the legacy label as the expected output.

    We allow the substring inside larger words (`LOCALE`, `LOCAL_TZ`,
    etc.) — only the standalone token is forbidden.
    """
    import re

    # Arrange
    pattern = re.compile(r"(?<![A-Z_])LOCAL(?![A-Z_])")
    # Act
    offenders: dict[str, list[str]] = {}
    for script in ALL_SCRIPTS:
        text = script.read_text()
        # Strip comment lines that explicitly say "old label was LOCAL" —
        # those are documentation of the change, not a stale claim.
        # The current scripts contain no such mention; this guard keeps
        # the test honest if someone re-introduces the discussion.
        matches = [
            line
            for line in text.splitlines()
            if pattern.search(line) and "old" not in line.lower()
        ]
        if matches:
            offenders[script.name] = matches
    # Assert
    assert not offenders, f"scripts mention bare LOCAL label: {offenders!r}"
