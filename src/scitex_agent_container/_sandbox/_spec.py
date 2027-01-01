"""``spec.sandbox`` — the sealed-run contract (parse + validate).

One optional top-level block. When present, every launch of the agent is a
*sealed run*:

* ``egress.allow`` — the ONLY ``host:port`` pairs the agent can reach (HTTP
  CONNECT through a host-side proxy); everything else is refused and logged.
* ``egress.forward`` (optional) — plain-TCP forwards for endpoints that are
  not TLS, e.g. a self-hosted OpenAI-compatible server reached through a
  loopback tunnel on the host (``http://127.0.0.1:18780/v1``). Each entry
  ``{listen: 127.0.0.1:LPORT, to: IP:PORT}`` makes the in-container gateway
  serve ``127.0.0.1:LPORT`` and carry each connection to EXACTLY ``IP:PORT``
  through the same host proxy, which decides on and logs it like any other
  tunnel. ``to`` is an IP literal (no name, so no DNS and no rebinding).
* ``env`` — the container environment is reduced to ``env.allow`` + the
  keys of ``spec.apptainer.env`` + ONE model key (``env.model_key``) + the
  small declared set of SAC launch wiring (:data:`._env_policy.SAC_WIRING`).
  Fleet-default env, fleet-default binds and the host environment never
  reach the container.
* ``run`` — each run gets a fresh writable layer under ``run.root`` (a
  ``run.size``-capped overlay image, a fresh ``$HOME``, ``/tmp`` and
  ``/uvwork``), removed or archived afterwards (``run.after``), and a
  machine-readable ``outcome.json``.
* ``tools`` — the ONLY built-in tools the harness registers. Required for
  Claude Code, refused for other harnesses (:mod:`._tools`): some of its tools
  run at the provider, over the one host the seal has to allow.

Every sub-key is REQUIRED once the block is present (the explicit-spec
ruling) except ``egress.forward``, which only ever ADDS one exact target
(absent = no forward), and ``tools`` (see above); unknown keys are refused so a typo can never silently
weaken the seal.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass

from ._tools import parse_tools

__all__ = [
    "AFTER_MODES",
    "FORWARD_LISTEN_HOST",
    "SandboxSpec",
    "parse_allow_entry",
    "parse_forward_entry",
    "parse_run_root",
    "parse_sandbox",
    "parse_size_mb",
]

AFTER_MODES = ("remove", "archive")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")
_KEYS = {
    "": {"egress", "env", "run", "tools"},
    "egress": {"allow", "forward"},
    "env": {"allow", "model_key"},
    "run": {"root", "size", "after", "in_memory"},
    "egress.forward[]": {"listen", "to"},
}
#: Keys that may be left out: a forward only ever ADDS a declared exact target;
#: a missing ``tools`` is refused later, where the harness is known.
_OPTIONAL = {"": {"tools"}, "egress": {"forward"}, "run": {"in_memory"}}
#: The only address a forward listens on inside the sealed namespace.
FORWARD_LISTEN_HOST = "127.0.0.1"
#: In-container ports a forward may not take (netgw's own proxy relay).
_RESERVED_LISTEN_PORTS = frozenset({3128})
#: A run root must be durable, host-private disk — never a RAM/tmp mount.
_FORBIDDEN_ROOTS = ("/tmp", "/var/tmp", "/dev/shm", "/run")
#: ``run.in_memory: true`` states the opposite on purpose: nothing of the run,
#: above all its sign-in, may be written to a disk. The caller takes the results.
_MEMORY_ROOT = "/dev/shm"


@dataclass(frozen=True)
class SandboxSpec:
    """Parsed ``spec.sandbox`` (immutable).

    ``model_key`` is ``None`` only for a plain-command run (``sac sandbox
    exec``, :mod:`._exec`): no harness, so no model key. ``parse_sandbox``
    (an agent spec) always requires it.
    """

    egress_allow: tuple[tuple[str, int], ...]
    env_allow: tuple[str, ...]
    model_key: str | None
    run_root: str
    run_size_mb: int
    run_after: str
    #: ``((listen_port, to_ip, to_port), ...)`` — see ``egress.forward``.
    egress_forward: tuple[tuple[int, str, int], ...] = ()
    #: Built-in tools the harness registers; ``()`` = not declared.
    tools: tuple[str, ...] = ()
    #: ``run_root`` must be on a tmpfs mounted with noswap (:mod:`._memory`).
    run_in_memory: bool = False

    @property
    def egress_allow_strings(self) -> list[str]:
        return [f"{h}:{p}" for h, p in self.egress_allow]

    @property
    def egress_forward_targets(self) -> tuple[tuple[str, int], ...]:
        """The exact ``(ip, port)`` pairs the host proxy admits for forwards."""
        return tuple(dict.fromkeys((h, p) for _, h, p in self.egress_forward))

    @property
    def egress_forward_strings(self) -> list[str]:
        """``LPORT=IP:PORT`` (netgw's ``--forward`` form; IPv6 bracketed)."""
        return [f"{lp}={_authority(h, p)}" for lp, h, p in self.egress_forward]


def _authority(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def host_view_url(config, url: str) -> str:
    """``url`` as the HOST reaches it: a sealed forward's listen -> its ``to``.

    The agent's endpoint URL names the in-container forward
    (``http://127.0.0.1:3129/v1``); a host-side preflight (key liveness,
    ``sac agents check``) must probe the target that forward carries to
    (``http://127.0.0.1:18780/v1``). Any other URL is returned unchanged.
    """
    sb = getattr(config, "sandbox", None)
    forwards = getattr(sb, "egress_forward", None) or ()
    if not forwards or not url:
        return url
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return url
    if parts.hostname != FORWARD_LISTEN_HOST or port is None:
        return url
    for lport, host, to_port in forwards:
        if lport == port:
            return urlunsplit(parts._replace(netloc=_authority(host, to_port)))
    return url


def _fail(path: str, msg: str) -> ValueError:
    return ValueError(f"spec.sandbox{('.' + path) if path else ''}: {msg}")


def _mapping(raw, path: str) -> dict:
    if not isinstance(raw, dict):
        raise _fail(path, f"must be a mapping, got {type(raw).__name__}")
    allowed = _KEYS[path]
    unknown = sorted(set(map(str, raw)) - allowed)
    missing = sorted(allowed - _OPTIONAL.get(path, set()) - set(map(str, raw)))
    if unknown:
        raise _fail(path, f"unknown keys {unknown}; valid keys: {sorted(allowed)}")
    if missing:
        raise _fail(path, f"missing required keys {missing} (every key is explicit)")
    return raw


def parse_allow_entry(entry) -> tuple[str, int]:
    """``"host:port"`` -> ``(host, port)``. No scheme, path, wildcard or IP range."""
    if not isinstance(entry, str) or not entry.strip():
        raise _fail("egress.allow", f"entry {entry!r} must be a 'host:port' string")
    text = entry.strip().lower()
    host, sep, port = text.rpartition(":")
    if not sep or not host or not port.isdigit():
        raise _fail(
            "egress.allow", f"entry {entry!r} must be 'host:port' (e.g. pypi.org:443)"
        )
    if not _HOST.match(host) or host.replace(".", "").isdigit():
        raise _fail(
            "egress.allow",
            f"entry {entry!r}: host {host!r} must be a plain DNS name "
            "(no scheme, path, wildcard or IP literal)",
        )
    n = int(port)
    if not 1 <= n <= 65535:
        raise _fail("egress.allow", f"entry {entry!r}: port out of range")
    return host, n


def _port(text: str, path: str, entry) -> int:
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise _fail(path, f"entry {entry!r}: port must be 1..65535")
    return int(text)


def _split_ip_port(text: str, path: str, entry) -> tuple[ipaddress._BaseAddress, int]:
    text = str(text).strip()
    if text.startswith("["):
        host, sep, rest = text[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    else:
        host, sep, port = text.rpartition(":")
    if not sep or not host:
        raise _fail(path, f"entry {entry!r}: {text!r} must be IP:PORT")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        raise _fail(
            path,
            f"entry {entry!r}: {host!r} must be an IP literal (e.g. 127.0.0.1); "
            "a name would be resolved at connect time (DNS rebinding)",
        ) from None
    return ip, _port(port, path, entry)


def parse_forward_entry(entry) -> tuple[int, str, int]:
    """``{listen: 127.0.0.1:LPORT, to: IP:PORT}`` -> ``(lport, ip, port)``.

    ``listen`` is always ``127.0.0.1`` (inside the sealed namespace; never
    netgw's own relay port). ``to`` is an IP literal — no name is ever
    resolved, so the target cannot move after validation — and may not be an
    unspecified, multicast or broadcast address. The returned ip is in
    canonical form (IPv4-mapped IPv6 is unwrapped), which is what the
    gateway sends in CONNECT and the proxy compares against exactly.
    """
    path = "egress.forward"
    if not isinstance(entry, dict):
        raise _fail(path, f"entry {entry!r} must be a mapping {{listen, to}}")
    _mapping(entry, "egress.forward[]")
    lhost, lport = _split_ip_port(entry["listen"], path, entry)
    if str(lhost) != FORWARD_LISTEN_HOST:
        raise _fail(path, f"entry {entry!r}: listen must be {FORWARD_LISTEN_HOST}:PORT")
    if lport in _RESERVED_LISTEN_PORTS:
        raise _fail(path, f"entry {entry!r}: listen port {lport} is the gateway's own")
    ip, port = _split_ip_port(entry["to"], path, entry)
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    if ip.is_unspecified or ip.is_multicast or str(ip) == "255.255.255.255":
        raise _fail(path, f"entry {entry!r}: {ip} is not a single host")
    return lport, str(ip), port


def parse_forwards(raw) -> tuple[tuple[int, str, int], ...]:
    """``egress.forward`` list -> entries; listen ports must be distinct."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise _fail("egress.forward", f"must be a list, got {type(raw).__name__}")
    out = [parse_forward_entry(e) for e in raw]
    ports = [lp for lp, _, _ in out]
    dup = sorted({p for p in ports if ports.count(p) > 1})
    if dup:
        raise _fail("egress.forward", f"listen ports {dup} are used twice")
    return tuple(out)


def parse_size_mb(size) -> int:
    """``"4G"`` / ``"512M"`` / ``"2048MB"`` -> integer MB (> 0)."""
    m = re.fullmatch(r"\s*(\d+)\s*(M|MB|G|GB)\s*", str(size or ""), re.IGNORECASE)
    if not m:
        raise _fail("run.size", f"{size!r} must be <int>M|MB|G|GB (e.g. '4G')")
    n = int(m.group(1)) * (1024 if m.group(2).upper().startswith("G") else 1)
    if n <= 0:
        raise _fail("run.size", "must be > 0")
    return n


def _names(raw, path: str) -> tuple[str, ...]:
    if not isinstance(raw, list):
        raise _fail(path, f"must be a list of env var names, got {type(raw).__name__}")
    out = []
    for item in raw:
        if not isinstance(item, str) or not _ENV_NAME.match(item):
            raise _fail(path, f"{item!r} is not an environment variable name")
        out.append(item)
    return tuple(dict.fromkeys(out))


def parse_run_root(raw, *, in_memory: bool = False) -> str:
    """An absolute run root on durable disk; tmp/RAM mounts are refused.

    With ``in_memory`` the root must be below ``/dev/shm`` instead, and the
    resolved path is returned. Which mount it is on is the launcher's question
    (:mod:`._memory`): a definition is also read on other machines.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise _fail("run.root", "must be an absolute path string")
    root = os.path.expanduser(os.path.expandvars(raw.strip()))
    if not os.path.isabs(root):
        raise _fail("run.root", f"{raw!r} must be absolute")
    real = os.path.realpath(root)
    if in_memory:
        if not real.startswith(_MEMORY_ROOT + "/"):
            raise _fail(
                "run.root",
                f"{raw!r} resolves to {real!r}, but run.in_memory needs a folder "
                f"below {_MEMORY_ROOT}",
            )
        return real  # the checked path itself; the launcher checks it again
    for bad in _FORBIDDEN_ROOTS:
        if real == bad or real.startswith(bad + "/"):
            raise _fail(
                "run.root",
                f"{raw!r} resolves to {real!r} under {bad} — per-run layers must "
                "live on durable host disk (e.g. /scratch/$USER/sac-runs), never tmp",
            )
    return os.path.normpath(root)


def parse_sandbox(spec: dict) -> SandboxSpec | None:
    """Parse ``spec.sandbox``; ``None`` when the block is absent or null."""
    raw = spec.get("sandbox")
    if raw is None:
        return None
    top = _mapping(raw, "")
    egress = _mapping(top["egress"], "egress")
    env = _mapping(top["env"], "env")
    run = _mapping(top["run"], "run")

    forward = parse_forwards(egress.get("forward"))
    allow_raw = egress["allow"]
    if not isinstance(allow_raw, list) or not (allow_raw or forward):
        raise _fail(
            "egress.allow",
            "must be a NON-EMPTY list of 'host:port' (the model endpoint at least; "
            "may be [] only when egress.forward names it)",
        )
    allow = tuple(dict.fromkeys(parse_allow_entry(e) for e in allow_raw))

    model_key = env["model_key"]
    if not isinstance(model_key, str) or not _ENV_NAME.match(model_key):
        raise _fail(
            "env.model_key", f"{model_key!r} is not an environment variable name"
        )

    after = run["after"]
    if after not in AFTER_MODES:
        raise _fail("run.after", f"{after!r} must be one of {list(AFTER_MODES)}")

    in_memory = run.get("in_memory", False)
    if not isinstance(in_memory, bool):
        raise _fail("run.in_memory", f"{in_memory!r} must be true or false")

    return SandboxSpec(
        egress_allow=allow,
        env_allow=_names(env["allow"], "env.allow"),
        model_key=model_key,
        run_root=parse_run_root(run["root"], in_memory=in_memory),
        run_size_mb=parse_size_mb(run["size"]),
        run_after=after,
        egress_forward=forward,
        tools=parse_tools(top.get("tools")),
        run_in_memory=in_memory,
    )
