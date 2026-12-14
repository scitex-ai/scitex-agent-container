"""Hermes never sends a field the provider declares unsupported (wire capture).

Runs the real Hermes CLI one-shot against a local capture server that
records every request body and, like a vLLM model with a narrow effort
vocabulary, answers HTTP 400 to ``reasoning_effort: medium``.

Hermes is located by, in order:

* ``SAC_TEST_HERMES_SIF`` — an agent image; runs its
  ``/opt/hermes-agent/.venv/bin/python`` under ``apptainer exec``;
* ``SAC_TEST_HERMES_PYTHON`` — a host interpreter for a Hermes checkout
  (e.g. ``~/.hermes/hermes-agent/venv/bin/python``); ``SAC_TEST_HERMES_ROOT``
  names the checkout when the interpreter does not import ``hermes_cli``;
* ``/opt/hermes-agent/.venv/bin/python`` when running inside the image.

Without any of them the tests skip.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from scitex_agent_container.config._hermes_config import compile_hermes_config
from scitex_agent_container.config._launch_plan import compile_launch_plan

_IMAGE_PYTHON = "/opt/hermes-agent/.venv/bin/python"
_REASONING_KEYS = ("reasoning_effort", "reasoning", "chat_template_kwargs", "think")
_ACCEPTED_EFFORTS = ("xhigh", "high", "low", "off")


def _hermes_argv(home: Path) -> list[str]:
    image = os.environ.get("SAC_TEST_HERMES_SIF", "")
    if image:
        if shutil.which("apptainer") is None:
            pytest.skip("SAC_TEST_HERMES_SIF set but apptainer is not installed")
        return [
            "apptainer", "exec", "--cleanenv", "--home", str(home),
            "--env", f"HERMES_HOME={home}", "--env", "CAPTURE_KEY=capture",
            image, _IMAGE_PYTHON,
        ]  # fmt: skip
    python = os.environ.get("SAC_TEST_HERMES_PYTHON", "")
    if not python and Path(_IMAGE_PYTHON).is_file():
        python = _IMAGE_PYTHON
    if not python:
        pytest.skip("no Hermes: set SAC_TEST_HERMES_SIF or SAC_TEST_HERMES_PYTHON")
    return [python]


def _hermes_env(home: Path) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "HERMES_HOME": str(home),
        "CAPTURE_KEY": "capture",
    }
    root = os.environ.get("SAC_TEST_HERMES_ROOT", "")
    if root and not os.environ.get("SAC_TEST_HERMES_SIF"):
        env["PYTHONPATH"] = root
    return env


class _Capture(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _CaptureHandler)
        self.bodies: list[dict] = []


class _CaptureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        return

    def _reply(self, status: int, payload: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        listing = {"object": "list", "data": [{"id": "capture-model"}]}
        self._reply(200, json.dumps(listing).encode(), "application/json")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        if not self.path.endswith("/chat/completions"):
            self._reply(404, b"{}", "application/json")
            return
        self.server.bodies.append(body)
        effort = body.get("reasoning_effort")
        if effort is not None and effort not in _ACCEPTED_EFFORTS:
            error = {
                "error": {"message": f"unsupported reasoning_effort value: {effort!r}"}
            }
            self._reply(400, json.dumps(error).encode(), "application/json")
            return
        chunk = {
            "id": "c", "object": "chat.completion.chunk", "created": 1,
            "model": body.get("model"),
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": "pong"},
                         "finish_reason": "stop"}],
        }  # fmt: skip
        stream = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()
        self._reply(200, stream, "text/event-stream")


@contextmanager
def _capture():
    server = _Capture()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _run_hermes(tmp_path: Path, *, omit: list[str] | None) -> list[dict]:
    home = tmp_path / "hermes-home"
    home.mkdir()
    argv = _hermes_argv(home)
    with _capture() as server:
        endpoint = {
            "url": f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
            "auth": {"kind": "bearer", "env": "CAPTURE_KEY"},
        }
        if omit is not None:
            endpoint["omit_request_fields"] = omit
        spec = {
            "harness": "hermes",
            "launch_mode": "headless",
            "container": {"backend": "apptainer"},
            "engine": "capture",
            "available_engines": {
                "capture": {
                    "model": "capture-model",
                    "endpoints": {"openai-chat-completions": endpoint},
                }
            },
        }
        rendered = compile_hermes_config(
            compile_launch_plan(spec, agent_name="omit-wire"), workdir=str(home)
        )
        (home / "config.yaml").write_text(yaml.safe_dump(rendered), encoding="utf-8")
        env = _hermes_env(home)
        subprocess.run(
            [*argv, "-m", "hermes_cli.main", "-z", "Reply with the word pong."],
            env=env, cwd=home, capture_output=True, text=True, timeout=180,
        )  # fmt: skip
        return list(server.bodies)


@pytest.mark.timeout(240)
def test_declared_omission_keeps_every_reasoning_field_off_the_wire(tmp_path):
    # Arrange
    omit = ["reasoning_effort"]
    # Act
    bodies = _run_hermes(tmp_path, omit=omit)
    # Assert
    assert len(bodies) == 1 and not any(k in bodies[0] for k in _REASONING_KEYS)


@pytest.mark.timeout(240)
def test_without_omission_hermes_sends_its_default_effort_first(tmp_path):
    # Arrange: positive control — the capture really sees the field when present.
    omit = None
    # Act
    bodies = _run_hermes(tmp_path, omit=omit)
    # Assert
    assert bodies and bodies[0].get("reasoning_effort") == "medium"
