"""The test database has to reach the workers of pytest-xdist.

A worker without it skips every database test, and the run stays green.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_DSN = "postgresql://tester@127.0.0.1:2/throwaway"
_PROBE = '''
from tests import _store_isolation as isolation


def test_worker_knows_the_database(worker_id):
    assert worker_id != "master"
    assert (isolation.PG_BASE_DSN, isolation.PG_TEST_USER) == ({dsn!r}, "tester")
'''


@pytest.mark.parametrize("variable", ["SCITEX_STORE_DSN", "SAC_TEST_PG_DSN"])
def test_xdist_workers_get_the_test_database(tmp_path, variable):
    # Arrange
    pytest.importorskip("xdist")
    probe = tmp_path / "test_probe.py"
    probe.write_text(_PROBE.format(dsn=_DSN), encoding="utf-8")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("SAC_TEST_PG_", "PYTEST_")) and key != "SCITEX_STORE_DSN"
    }
    env.update({variable: _DSN, "PGUSER": "tester", "PYTHONPATH": str(_ROOT)})
    # Act
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-n", "1", "-p", "no:cacheprovider"]
        + ["-p", "tests._store_isolation", "--rootdir", str(tmp_path), str(probe)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    # Assert
    assert "1 passed" in run.stdout, run.stdout + run.stderr
