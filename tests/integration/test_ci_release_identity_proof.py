"""A failed-only re-run of the release workflow must say so, not look like tampering.

The artifact proof written by the build job binds the run ATTEMPT. "Re-run
failed jobs" starts a new attempt for the publish job but keeps the build
artifact (and its proof) from the earlier attempt, so the publish-side
verification can never pass. It used to fail with the same generic message as
real byte tampering; it now names the cause and the remedy. Real differences
keep the generic refusal (control).
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
from pathlib import Path

import pytest

CI_SCRIPT = (
    Path(__file__).resolve().parents[2] / ".github" / "ci" / "release-identity.py"
)


@pytest.fixture(scope="module")
def release_identity():
    spec = importlib.util.spec_from_file_location("release_identity", CI_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _proof(attempt: str, sha: str = "a" * 64) -> dict:
    return {
        "schema": "scitex-agent-container-release/v1",
        "tag": "v1.2.3",
        "run": "100",
        "attempt": attempt,
        "files": [{"name": "pkg.whl", "sha256": sha}],
        "run_witness": {"attempt": attempt},
    }


def _message(release_identity, stored: dict, proof: dict) -> str:
    try:
        release_identity.check_stored_proof(stored, proof)
    except ValueError as exc:
        return str(exc)
    return ""


def test_identical_proof_is_accepted(release_identity):
    # Arrange
    stored, proof = _proof("1"), _proof("1")
    # Act
    message = _message(release_identity, stored, proof)
    # Assert
    assert message == ""


def test_attempt_mismatch_names_failed_only_rerun(release_identity):
    # Arrange
    stored, proof = _proof("1"), _proof("4")
    # Act
    message = _message(release_identity, stored, proof)
    # Assert
    assert message.startswith("failed-only re-run detected: re-run the whole workflow")


def test_attempt_mismatch_reports_both_attempts(release_identity):
    # Arrange
    stored, proof = _proof("1"), _proof("4")
    # Act
    message = _message(release_identity, stored, proof)
    # Assert
    assert "attempt 1" in message and "attempt 4" in message


def test_byte_difference_in_same_attempt_keeps_generic_refusal(release_identity):
    # Arrange
    stored, proof = _proof("2", sha="a" * 64), _proof("2", sha="b" * 64)
    # Act
    message = _message(release_identity, stored, proof)
    # Assert
    assert message == "artifact proof or byte identity differs"


def test_verify_branch_uses_the_helper():
    # Arrange
    source = CI_SCRIPT.read_text(encoding="utf-8")
    # Act
    wired = "check_stored_proof(json.loads(regular_bytes(path)), proof)" in source
    # Assert
    assert wired


COMMIT = "c" * 40
PYPROJECT = b'[project]\nname = "scitex-agent-container"\nversion = "1.2.3"\n'


def _github(status: str, asked: list):
    """Answer the release check like GitHub, for a tag at COMMIT."""

    def query(path):
        asked.append(path)
        if "/git/ref/tags/" in path:
            return {
                "ref": "refs/tags/v1.2.3",
                "object": {"type": "commit", "sha": COMMIT},
            }
        if "/compare/" in path:
            return {"base_commit": {"sha": COMMIT}, "status": status}
        blob = b"blob %d\0" % len(PYPROJECT) + PYPROJECT
        return {
            "encoding": "base64",
            "content": base64.b64encode(PYPROJECT).decode(),
            "sha": hashlib.sha1(blob).hexdigest(),
        }

    return query


def test_release_on_develop_history_is_accepted(release_identity):
    # Arrange
    query = _github("ahead", [])
    # Act
    identity = release_identity.resolve("v1.2.3", query)
    # Assert
    assert identity["commit"] == COMMIT


def test_release_outside_develop_history_is_refused(release_identity):
    # Arrange
    query = _github("diverged", [])
    # Act
    refused = pytest.raises(ValueError, match="accepted develop history")
    # Assert
    with refused:
        release_identity.resolve("v1.2.3", query)


def test_history_question_leaves_out_the_file_list(release_identity):
    # Arrange
    asked = []
    # Act
    release_identity.resolve("v1.2.3", _github("ahead", asked))
    # Assert
    assert any(path.endswith("...develop?per_page=1&page=2") for path in asked)
