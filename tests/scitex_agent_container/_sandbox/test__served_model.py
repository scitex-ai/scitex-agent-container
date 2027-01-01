"""``served_model``: which model actually served a sealed run.

A real HTTP server on 127.0.0.1 (stdlib, in a thread) plays the provider;
the code under test is not replaced by anything.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from scitex_agent_container._sandbox._layout import RunPaths
from scitex_agent_container._sandbox._run import prepare_run_dir
from scitex_agent_container._sandbox._served_model import (
    identity_record,
    served_model_entry,
    served_model_record,
)
from scitex_agent_container._sandbox._spec import parse_sandbox
from scitex_agent_container.config import AgentConfig, ProviderSpec

KEY_ENV = "SAC_TEST_SERVED_MODEL_KEY"
KEY = "sk-served-model-test-4f1d9a7c2b"
WRONG_KEY = "sk-wrong-key-value-123"
MODELS = {
    "object": "list",
    "data": [
        {
            "id": "qwen-reader",
            "object": "model",
            "created": 1765000000,
            "owned_by": "vllm",
            "root": "/models/Qwen3-32B@0123abcd",
            "max_model_len": 32768,
            "permission": [{"id": "perm-1"}],
        }
    ],
}
EXPECTED_MODEL = {
    "id": "qwen-reader",
    "root": "/models/Qwen3-32B@0123abcd",
    "max_model_len": 32768,
    "owned_by": "vllm",
    "created": 1765000000,
}


class _Provider(BaseHTTPRequestHandler):
    seen_auth: list[str] = []

    def do_GET(self):  # noqa: N802
        auth = self.headers.get("Authorization", "")
        type(self).seen_auth.append(auth)
        if self.path != "/v1/models":
            self.send_response(404)
            self.end_headers()
            return
        if auth != f"Bearer {KEY}":
            body = json.dumps({"error": f"bad key {auth}"}).encode()
            self.send_response(401)
        else:
            body = json.dumps(MODELS).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def provider_port():
    _Provider.seen_auth = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def _with_key(value):
    previous = os.environ.get(KEY_ENV)
    os.environ[KEY_ENV] = value
    return previous


def _restore_key(previous):
    if previous is None:
        os.environ.pop(KEY_ENV, None)
    else:
        os.environ[KEY_ENV] = previous


@pytest.fixture
def right_key():
    previous = _with_key(KEY)
    yield KEY
    _restore_key(previous)


@pytest.fixture
def wrong_key():
    previous = _with_key(WRONG_KEY)
    yield WRONG_KEY
    _restore_key(previous)


def _config(base_url, *, forward=(), identity_file=""):
    sandbox = parse_sandbox(
        {
            "sandbox": {
                "egress": {
                    "allow": [] if forward else ["pypi.org:443"],
                    "forward": list(forward),
                },
                "env": {"allow": [], "model_key": "MODEL_KEY"},
                "run": {
                    "root": "/scratch/someone/runs",
                    "size": "1G",
                    "after": "remove",
                },
            }
        }
    )
    cfg = AgentConfig(name="reader", runtime="tui", workdir="/w", sandbox=sandbox)
    cfg.claude.provider = ProviderSpec(
        base_url=base_url, auth_token_env=KEY_ENV, identity_file=identity_file
    )
    return cfg


@pytest.fixture
def ok_record(provider_port, right_key):
    return served_model_record(_config(f"http://127.0.0.1:{provider_port}/v1"))


@pytest.fixture
def rejected_record(provider_port, wrong_key):
    return served_model_record(_config(f"http://127.0.0.1:{provider_port}"))


def test_a_200_records_the_served_models(ok_record):
    # Arrange
    expected = [EXPECTED_MODEL]
    # Act
    models = ok_record["models"]
    # Assert
    assert models == expected


def test_a_200_records_no_error(ok_record):
    # Arrange
    rec = ok_record
    # Act
    errors = rec["errors"]
    # Assert
    assert errors == []


def test_the_probe_sends_the_key_as_a_bearer_token(ok_record):
    # Arrange
    rec = ok_record
    # Act
    seen = _Provider.seen_auth
    # Assert
    assert rec and seen == [f"Bearer {KEY}"]


def test_a_401_is_one_error_string(rejected_record):
    # Arrange
    rec = rejected_record
    # Act
    errors = rec["errors"]
    # Assert
    assert len(errors) == 1 and "HTTP 401" in errors[0]


def test_a_401_is_asked_once_never_retried(rejected_record):
    # Arrange
    rec = rejected_record
    # Act
    attempts = len(_Provider.seen_auth)
    # Assert
    assert rec and attempts == 1


def test_a_401_does_not_echo_the_rejected_key(rejected_record):
    # Arrange
    rec = rejected_record
    # Act
    dumped = json.dumps(rec)
    # Assert
    assert WRONG_KEY not in dumped


def test_an_unreachable_endpoint_is_recorded_as_an_error(right_key):
    # Arrange: a port nothing listens on
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cfg = _config(f"http://127.0.0.1:{port}/v1")
    # Act
    rec = served_model_record(cfg, timeout=2)
    # Assert
    assert rec["models"] == [] and len(rec["errors"]) == 1


def test_the_forward_listen_is_probed_at_its_target(provider_port, right_key):
    # Arrange: the agent's URL names the in-container forward (3129)
    cfg = _config(
        "http://127.0.0.1:3129/v1",
        forward=[{"listen": "127.0.0.1:3129", "to": f"127.0.0.1:{provider_port}"}],
    )
    # Act
    rec = served_model_record(cfg)
    # Assert
    assert (rec["base_url"], rec["models"]) == (
        f"http://127.0.0.1:{provider_port}/v1",
        [EXPECTED_MODEL],
    )


def _identity(tmp_path, doc):
    path = tmp_path / "endpoint.json"
    path.write_text(json.dumps(doc))
    return path


def test_identity_file_content_is_copied(tmp_path):
    # Arrange
    doc = {"model_revision": "0123abcd", "serve_job_id": "job-77", "key_file": "/k/p"}
    path = _identity(tmp_path, doc)
    # Act
    rec, _ = identity_record(str(path))
    # Assert
    assert rec["content"] == doc


def test_identity_file_sha256_is_of_its_bytes(tmp_path):
    # Arrange
    path = _identity(tmp_path, {"model_revision": "0123abcd"})
    # Act
    rec, _ = identity_record(str(path))
    # Assert
    assert rec["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


SECRET_DOC = {
    "model_revision": "0123abcd",
    "api_key": "sk-secret-value",
    "auth": {"Bearer_Token": "tok-secret", "scheme": "bearer"},
    "db_password": "pw-secret",
}


def test_identity_file_secret_named_fields_are_stripped(tmp_path):
    # Arrange
    path = _identity(tmp_path, SECRET_DOC)
    # Act
    rec, _ = identity_record(str(path))
    # Assert
    assert rec["content"] == {
        "model_revision": "0123abcd",
        "auth": {"scheme": "bearer"},
    }


def test_identity_file_stripped_fields_are_listed(tmp_path):
    # Arrange
    path = _identity(tmp_path, SECRET_DOC)
    # Act
    rec, _ = identity_record(str(path))
    # Assert
    assert sorted(rec["stripped_keys"]) == [
        "api_key",
        "auth.Bearer_Token",
        "db_password",
    ]


def test_missing_identity_file_is_an_error_string(tmp_path, right_key):
    # Arrange
    missing = tmp_path / "gone.json"
    cfg = _config("", identity_file=str(missing))
    # Act
    rec = served_model_record(cfg)
    # Assert
    assert (
        rec["identity"],
        len(rec["errors"]),
        "FileNotFoundError" in rec["errors"][0],
    ) == (
        {"path": str(missing)},
        1,
        True,
    )


def test_no_provider_means_no_block():
    # Arrange
    cfg = AgentConfig(name="plain", runtime="tui", workdir="/w")
    # Act
    entry = served_model_entry(cfg)
    # Assert
    assert entry == {}


@pytest.fixture
def written_record(provider_port, right_key, tmp_path):
    # The identity file even carries the key under a harmless name.
    ident = _identity(tmp_path, {"serve_job_id": "job-77", "note": KEY, "api_key": KEY})
    cfg = _config(f"http://127.0.0.1:{provider_port}/v1", identity_file=str(ident))
    sb = SimpleNamespace(
        run_root=str(tmp_path / "runs"),
        run_in_memory=False,
        run_size_mb=1,
        run_after="remove",
        egress_allow_strings=[],
        egress_forward_strings=[],
        env_allow=(),
        model_key="MODEL_KEY",
        tools=(),
    )
    run_dir = prepare_run_dir(sb, "reader", record=served_model_entry(cfg))
    return RunPaths(Path(run_dir)).outcome.read_text()


def test_the_key_never_reaches_the_written_record(written_record):
    # Arrange
    text = written_record
    # Act
    present = KEY in text
    # Assert
    assert not present


def test_the_written_record_carries_the_served_model(written_record):
    # Arrange
    rec = json.loads(written_record)
    # Act
    block = rec["served_model"]
    # Assert
    assert (block["models"], block["identity"]["content"]["serve_job_id"]) == (
        [EXPECTED_MODEL],
        "job-77",
    )


SERVE_ENDPOINT_DOC = {
    "node": "r1n05",
    "host": "10.0.0.5",
    "port": 18780,
    "model": "qwen-reader",
    "max_model_len": 32768,
    "max_num_seqs": 16,
    "tool_call_parser": "hermes",
    "reasoning_parser": "qwen3",
    "started_utc": "2026-12-15T00:00:00Z",
    "ready_utc": "2026-12-15T00:05:00Z",
    "ends_utc": "2026-12-15T06:00:00Z",
    "job_id": "1234567",
    "key_file": "/home/u/.scitex/genai/serve.key",
    "model_path": "/models/Qwen3-32B",
    "model_revision": "0123abcd",
    "generation_config_sha256": "ab" * 32,
    "sampling_override": {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "max_tokens": 4096},
    "log_requests": True,
    "request_log": "/scratch/u/serve/requests.jsonl",
    "container_sha256": "cd" * 32,
    "vllm_version": "0.11.0",
    "selftest": {"ok": True, "prompt_tokens": 12, "completion_tokens": 3},
}


def test_a_serve_endpoint_file_is_copied_whole(tmp_path):
    # Arrange: key_file is a PATH; max_tokens / *_tokens are counts
    path = _identity(tmp_path, SERVE_ENDPOINT_DOC)
    # Act
    rec, _ = identity_record(str(path))
    # Assert
    assert rec["content"] == SERVE_ENDPOINT_DOC


@pytest.mark.parametrize("name", ["apiKey", "x-api-key", "access_token", "client_secret"])
def test_secret_names_in_any_spelling_are_stripped(tmp_path, name):
    # Arrange
    path = _identity(tmp_path, {"model": "m", name: "s3cr3t-value"})
    # Act
    rec, _ = identity_record(str(path))
    # Assert
    assert rec["content"] == {"model": "m"}
