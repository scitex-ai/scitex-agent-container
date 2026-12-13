"""LIVE ``sac sandbox exec --egress-forward``: plain HTTP to ONE host-loopback port.

Same preconditions as test_sandbox_exec_live.py (``SAC_SANDBOX_TEST_SIF`` +
``SAC_SANDBOX_TEST_ROOT``; skipped in CI). A real HTTP server on the HOST's
loopback stands in for a self-hosted model endpoint behind a tunnel; a second
one is a host-loopback service the sealed command must NOT reach. Asserts:
the forward reaches the endpoint with the request intact and is logged by the
host proxy; the other service is unreachable directly and through the proxy
(absolute-form and CONNECT), and so is absolute-form to the endpoint itself;
the refusals are logged; outcome.json records the forward policy.
"""

from __future__ import annotations

import http.server
import json
import os
import threading
from pathlib import Path

import pytest

from tests.integration.test_sandbox_exec_live import (  # noqa: F401 (pytestmark)
    PASS_VALUE,
    ROOT,
    _line,
    _sac,
    pytestmark,
)


class _Model(http.server.BaseHTTPRequestHandler):
    """A plain-HTTP OpenAI-compatible stand-in on the HOST's loopback."""

    def do_GET(self):  # noqa: N802 (http.server API)
        data = json.dumps(
            {"path": self.path, "auth": self.headers.get("Authorization")}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def _host_http() -> http.server.ThreadingHTTPServer:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Model)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


#: What the sealed command does with a forward 127.0.0.1:3129 -> the host's
#: model port, and with the host's OTHER loopback service (OTHER_PORT).
FORWARD_SCRIPT = """
echo "MODEL=$(curl -sS -m 20 -H "Authorization: Bearer $SAC_PASS_ME" http://127.0.0.1:3129/v1/models 2>&1)"
echo "OTHER_DIRECT=$(curl -sS -m 10 -o /dev/null -w '%{http_code}' http://127.0.0.1:OTHER_PORT/ 2>&1; echo " rc=$?")"
echo "OTHER_PROXY=$(curl -sS -m 10 -o /dev/null -w '%{http_code}' --noproxy '' -x http://127.0.0.1:3128 http://127.0.0.1:OTHER_PORT/ 2>&1; echo " rc=$?")"
echo "OTHER_CONNECT=$(curl -sS -m 10 -o /dev/null -w '%{http_code}' -p --noproxy '' -x http://127.0.0.1:3128 http://127.0.0.1:OTHER_PORT/ 2>&1; echo " rc=$?")"
echo "MODEL_VIA_PROXY=$(curl -sS -m 10 -o /dev/null -w '%{http_code}' --noproxy '' -x http://127.0.0.1:3128 http://127.0.0.1:MODEL_PORT/ 2>&1; echo " rc=$?")"
"""


@pytest.fixture(scope="module")
def forward_run():
    """One sealed run with a forward to a real host-loopback HTTP server."""
    model, other = _host_http(), _host_http()
    mport, oport = model.server_address[1], other.server_address[1]
    script = FORWARD_SCRIPT.replace("OTHER_PORT", str(oport)).replace(
        "MODEL_PORT", str(mport)
    )
    try:
        run = _sac(
            Path(ROOT) / f"exec-live-{os.getpid()}" / "forward",
            "--egress-forward",
            f"127.0.0.1:3129=127.0.0.1:{mport}",
            "--env-allow",
            "SAC_PASS_ME",
            command=["bash", "-c", script],
        )
    finally:
        model.shutdown()
        other.shutdown()
    return {**run, "model_port": mport, "other_port": oport}


def test_forward_reaches_the_host_loopback_endpoint(forward_run):
    # Arrange
    out = forward_run["out"]
    # Act
    got = json.loads(_line(out, "MODEL")[len("MODEL=") :])
    # Assert
    assert got == {"path": "/v1/models", "auth": f"Bearer {PASS_VALUE}"}


def test_forward_is_logged_by_the_host_proxy(forward_run):
    # Arrange
    rec = forward_run["rec"]
    # Act
    allowed = rec["egress"]["allowed"]
    # Assert
    assert allowed == {f"127.0.0.1:{forward_run['model_port']}": 1}


def test_other_host_loopback_port_is_unreachable_directly(forward_run):
    # Arrange
    out = forward_run["out"]
    # Act
    line = _line(out, "OTHER_DIRECT")
    # Assert
    assert "Failed to connect" in line


@pytest.mark.parametrize("key", ["OTHER_PROXY", "OTHER_CONNECT", "MODEL_VIA_PROXY"])
def test_proxy_refuses_everything_but_the_forward_tunnel(forward_run, key):
    # Arrange: absolute-form plain HTTP (even to the forward target) and a
    # CONNECT to another loopback port are both refused by the host proxy
    out = forward_run["out"]
    # Act
    line = _line(out, key)
    # Assert
    assert "403" in line


def test_forward_policy_is_recorded(forward_run):
    # Arrange
    rec = forward_run["rec"]
    # Act
    policy = rec["policy"]["egress_forward"]
    # Assert
    assert policy == [f"3129=127.0.0.1:{forward_run['model_port']}"]


def test_forward_refusals_are_logged(forward_run):
    # Arrange
    rec = forward_run["rec"]
    # Act
    blocked = Path(rec["egress"]["logs"]["blocked"]).read_text()
    # Assert
    assert f'"port": {forward_run["other_port"]}' in blocked
