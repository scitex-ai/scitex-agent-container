"""After a green release somebody looks whether PyPI really serves the version.

The step of the workflow runs with bash against a small web server of the test.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

FOLDER = Path(__file__).resolve().parents[2] / ".github/workflows"
WORKFLOW = yaml.safe_load((FOLDER / "check-pypi-after-release.yml").read_text())
RELEASE = "pypi-publish-and-github-release-on-tag.yml"
FILE = {"urls": [{"packagetype": "sdist"}]}
SINCE, UNTIL = "2027-01-02T08:00:00Z", "2027-01-02T08:20:00Z"
RELEASES = "/repos/o/p/releases?per_page=100"
OLDER = {"tag_name": "v1.2.2", "published_at": "2027-01-01T08:10:00Z"}
DRAFT = {"tag_name": "v1.2.4", "published_at": None}
BY_HAND = {RELEASES: [{"tag_name": "v1.2.3", "published_at": "2027-01-02T08:10:00Z"}, OLDER, DRAFT]}
ONLY_OLDER = {RELEASES: [OLDER], "/pypi/p/1.2.2/json": {"urls": [{"packagetype": "sdist"}]}}
SERVED = {"/pypi/p/1.2.3/json": FILE}


@pytest.fixture
def look():
    """Run the step; ``pages`` is what the server answers, all else is 404."""
    pages: dict = {}

    class Answers(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path in pages else 404)
            self.end_headers()
            self.wfile.write(json.dumps(pages.get(self.path, {})).encode())

        def log_message(self, *args):
            del args

    server = HTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f"http://127.0.0.1:{server.server_port}"

    def run(ref: str, answers: dict) -> int:
        pages.update(answers)
        env = {"PATH": os.environ["PATH"], "REF": ref, "REPO": "o/p", "TRIES": "2"}
        env |= {"GITHUB": here, "PYPI": here, "PAUSE": "0", "SINCE": SINCE, "UNTIL": UNTIL}
        script = WORKFLOW["jobs"]["served"]["steps"][0]["run"]
        return subprocess.run(["bash", "-e", "-c", script], env=env, timeout=30).returncode

    yield run
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(
    ("ref", "answers", "code"),
    [
        ("v1.2.3", SERVED, 0),
        ("v1.2.3", {}, 1),
        ("v1.2.3", {"/pypi/p/1.2.3/json": {"urls": []}}, 1),
        ("main", {**BY_HAND, **SERVED}, 0),
        ("main", {**BY_HAND, "/pypi/p/1.2.2/json": FILE}, 1),
        ("main", ONLY_OLDER, 1),
        ("main", SERVED, 1),
    ],
    ids=["served", "missing", "no files", "by hand", "by hand, missing", "only an older release", "no answer"],
)
def test_the_check_is_green_only_when_pypi_serves_files(look, ref, answers, code):
    # Arrange
    wanted = code
    # Act
    got = look(ref, answers)
    # Assert
    assert got == wanted


def test_the_check_waits_for_the_release_program():
    # Arrange
    name = yaml.safe_load((FOLDER / RELEASE).read_text())["name"]
    # Act
    waits_for = WORKFLOW[True]["workflow_run"]["workflows"]
    # Assert
    assert waits_for == [name]
