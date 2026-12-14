"""Which model actually served a sealed run: the ``served_model`` record block.

The engine name in a spec says what was ASKED for; a self-hosted endpoint
can serve a different checkpoint under the same name tomorrow. So at run
start SAC asks the provider itself, from the HOST side:

* ``GET <base>/models`` (OpenAI-compatible) with the run's key in the
  ``Authorization`` header. A ``base_url`` naming a sealed forward's
  in-container listen address is probed at the forward's ``to`` target
  (:func:`._spec.host_view_url`). One bounded attempt, never retried; a
  failure is an error string in the record, never a refused start.
* ``provider.identity_file`` (optional): a JSON document the serving side
  publishes (model revision, serve job id, container digest, ...). Its
  parsed content and sha256 are copied in; keys whose NAME looks secret
  are stripped (and listed), so a secret value is never copied.

The key value never reaches the block: it is not echoed, response bodies
of failed probes are not kept, and the finished block is scrubbed of the
key string as a last guard.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from ._outcome import utc_now
from ._spec import host_view_url

__all__ = ["identity_record", "served_model_entry", "served_model_record"]

#: Seconds for the one ``/models`` request.
PROBE_TIMEOUT_S = 10.0
_MAX_BODY = 1 << 20
_SECRET_WORDS = frozenset(
    {
        "key",
        "apikey",
        "token",
        "secret",
        "password",
        "passwd",
        "credential",
        "credentials",
    }
)
#: Fields kept from each ``/models`` entry (vLLM adds ``root``, ``max_model_len``).
_MODEL_FIELDS = ("id", "root", "max_model_len", "owned_by", "created")
_REDACTED = "<redacted>"


def _name_words(name: str) -> list[str]:
    """``"apiKey"`` / ``"x-api-key"`` / ``"max_tokens"`` -> lower-case words."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return [w for w in re.split(r"[^A-Za-z0-9]+", spaced.casefold()) if w]


def _is_secret_name(name: str) -> bool:
    """A key, token, secret or password by NAME (whole words, not substrings).

    Whole words so a count or a path survives: ``max_tokens``,
    ``prompt_tokens`` and ``key_file`` (a path to the key, not the key)
    are kept; ``api_key``, ``apiKey``, ``access_token``, ``db_password``
    are stripped.
    """
    if name.casefold() == "key_file":
        return False
    return any(w in _SECRET_WORDS for w in _name_words(name))


def _strip_secrets(value: Any, path: str, stripped: list[str]) -> Any:
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            here = f"{path}.{k}" if path else str(k)
            if _is_secret_name(str(k)):
                stripped.append(here)
                continue
            out[k] = _strip_secrets(v, here, stripped)
        return out
    if isinstance(value, list):
        return [
            _strip_secrets(v, f"{path}[{i}]", stripped) for i, v in enumerate(value)
        ]
    return value


def identity_record(identity_file: str) -> tuple[dict, str | None]:
    """``({"path", "sha256", "content", "stripped_keys"}, error)`` for one file."""
    path = Path(identity_file).expanduser()
    rec: dict[str, Any] = {"path": str(path)}
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return rec, f"identity_file {path}: {type(exc).__name__}: {exc.strerror or exc}"
    rec["sha256"] = hashlib.sha256(raw).hexdigest()
    try:
        content = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return rec, f"identity_file {path}: not JSON ({type(exc).__name__})"
    stripped: list[str] = []
    rec["content"] = _strip_secrets(content, "", stripped)
    if stripped:
        rec["stripped_keys"] = stripped
    return rec, None


def _public_url(url: str) -> str:
    """``url`` without userinfo, query or fragment (none of which is identity)."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = f"{host}:{port}" if port else host
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def _models_url(base_url: str) -> str:
    trimmed = base_url.rstrip("/")
    return f"{trimmed}/models" if trimmed.endswith("/v1") else f"{trimmed}/v1/models"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: N802
        return None


def _probe_models(url: str, key: str, timeout: float) -> tuple[list[dict], str | None]:
    """One bounded ``GET url``: ``(models, error)``. Never raises, never retries."""
    headers = {
        "Accept": "application/json",
        "User-Agent": "scitex-agent-container/served-model",
    }
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(url, headers=headers, method="GET")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(_MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        exc.close()
        return [], f"GET {_public_url(url)}: HTTP {exc.code}"
    except (OSError, ValueError) as exc:
        reason = getattr(exc, "reason", None) or exc
        return [], f"GET {_public_url(url)}: {type(exc).__name__}: {reason}"
    if len(raw) > _MAX_BODY:
        return [], f"GET {_public_url(url)}: response larger than {_MAX_BODY} bytes"
    try:
        data = json.loads(raw.decode("utf-8")).get("data")
    except (UnicodeDecodeError, ValueError, AttributeError):
        return [], f"GET {_public_url(url)}: response is not an OpenAI model list"
    if not isinstance(data, list):
        return [], f"GET {_public_url(url)}: response has no 'data' list"
    models = [
        {f: entry.get(f) for f in _MODEL_FIELDS if f in entry}
        for entry in data
        if isinstance(entry, dict)
    ]
    return models, None


def _scrub(value: Any, secret: str) -> Any:
    if not secret:
        return value
    if isinstance(value, str):
        return value.replace(secret, _REDACTED)
    if isinstance(value, dict):
        return {_scrub(k, secret): _scrub(v, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, secret) for v in value]
    return value


def served_model_record(
    config: Any, *, timeout: float = PROBE_TIMEOUT_S
) -> dict | None:
    """The ``served_model`` block for ``config``'s provider; ``None`` without one.

    ``None`` when the run's engine declares no provider endpoint and no
    ``identity_file`` (an OAuth or native-harness backend: nothing to ask).
    """
    claude = getattr(config, "claude", None)
    provider = getattr(claude, "provider", None) if claude is not None else None
    if provider is None:
        return None
    base_url = str(getattr(provider, "base_url", "") or "")
    identity_file = str(getattr(provider, "identity_file", "") or "")
    if not base_url and not identity_file:
        return None
    rec: dict[str, Any] = {"probed_at": utc_now(), "models": [], "errors": []}
    key = ""
    if base_url:
        host_url = host_view_url(config, base_url)
        rec["base_url"] = _public_url(host_url)
        from ..runtimes._apptainer_provider import (
            ProviderEnvError,
            resolve_provider_api_key,
        )

        try:
            key = resolve_provider_api_key(config)
        except ProviderEnvError as exc:
            rec["errors"].append(f"no key, probed without one: {exc}")
        models, error = _probe_models(_models_url(host_url), key, timeout)
        rec["models"] = models
        if error:
            rec["errors"].append(error)
    if identity_file:
        identity, error = identity_record(identity_file)
        rec["identity"] = identity
        if error:
            rec["errors"].append(error)
    return _scrub(rec, key)


def served_model_entry(config: Any) -> dict:
    """``{"served_model": ...}`` for a prepared record, or ``{}`` without a provider."""
    rec = served_model_record(config)
    return {} if rec is None else {"served_model": rec}
