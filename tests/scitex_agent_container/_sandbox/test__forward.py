"""``spec.sandbox.egress.forward``: a plain-HTTP endpoint reached through the seal.

Real sockets, a real HTTP server, the real host proxy and the real gateway
forward code on a real event loop (no mocks). What stands in for the sealed
namespace is only the process boundary: the gateway's forward listener runs
in this process on an ephemeral loopback port instead of 127.0.0.1:LPORT
inside the namespace. The live sealed path is covered by
``tests/integration/test_sandbox_exec_live.py``.

Security properties asserted here:

* the forward reaches EXACTLY its target and the proxy logs it;
* another port on the same loopback address is refused and logged;
* the forward is not an open proxy (absolute-form and other CONNECTs are 403);
* a name is never a forward target (no DNS, so no rebinding);
* a forward target is admitted only by its exact string (no alternative
  spellings of the address).
"""

from __future__ import annotations

import asyncio
import http.server
import json
import socket
import threading
import time
import urllib.request

import pytest

from scitex_agent_container._sandbox import netgw
from scitex_agent_container._sandbox._proxy import ALLOWED_LOG, BLOCKED_LOG, EgressProxy
from scitex_agent_container._sandbox._spec import parse_forward_entry, parse_sandbox


class _Hello(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server API)
        body = json.dumps(
            {"path": self.path, "auth": self.headers.get("Authorization")}
        )
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def _http_server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Hello)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def model_server():
    srv = _http_server()
    yield srv.server_address[1]
    srv.shutdown()


@pytest.fixture
def other_server():
    """Another host-loopback service the sealed agent must NOT reach."""
    srv = _http_server()
    yield srv.server_address[1]
    srv.shutdown()


@pytest.fixture
def proxy(tmp_path, model_server):
    p = EgressProxy(
        tmp_path / "s" / "proxy.sock",
        tmp_path / "out",
        [],
        forward=[("127.0.0.1", model_server)],
    )
    p.start()
    yield p
    p.stop()


class _Loop:
    """A gateway forward listener on a background event loop."""

    def __init__(self, gw: netgw.Gateway):
        self.gw = gw
        self.loop = asyncio.new_event_loop()
        self.ports: list[int] = []
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)

            async def boot():
                _, gw.log_writer = await asyncio.open_unix_connection(gw.sock_path)
                gw.log_writer.write(b"STXLOG\n")
                self.servers = await gw.start_forwards()
                self.ports = [s.sockets[0].getsockname()[1] for s in self.servers]
                ready.set()

            self.loop.run_until_complete(boot())
            self.loop.run_forever()

        threading.Thread(target=run, daemon=True).start()
        ready.wait(10)

    def stop(self):
        self.loop.call_soon_threadsafe(self.loop.stop)


@pytest.fixture
def gateway(proxy, model_server):
    # lport 0: an ephemeral port stands in for 127.0.0.1:LPORT in the namespace
    gw = netgw.Gateway(str(proxy._sock.addr), None, [(0, "127.0.0.1", model_server)])
    loop = _Loop(gw)
    yield loop
    loop.stop()


def _get(port: int, path: str = "/v1/models") -> dict:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", headers={"Authorization": "Bearer k"}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=10) as resp:
        return json.loads(resp.read())


def _raw(proxy: EgressProxy, request: bytes) -> bytes:
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(5)
    s.connect(proxy._sock.addr)
    s.sendall(request)
    got = s.recv(1024)
    s.close()
    return got


# ------------------------------------------------------------- the path --
def test_forward_reaches_the_plain_http_endpoint(gateway):
    # Arrange
    port = gateway.ports[0]
    # Act
    got = _get(port)
    # Assert
    assert got == {"path": "/v1/models", "auth": "Bearer k"}


def test_forward_tunnel_is_logged_by_the_host_proxy(gateway, proxy, model_server):
    # Arrange
    _get(gateway.ports[0])
    # Act
    lines = (proxy.out_dir / ALLOWED_LOG).read_text().splitlines()
    # Assert
    ev = json.loads(lines[-1])
    assert (ev["host"], ev["port"], ev["forward"]) == ("127.0.0.1", model_server, True)


def test_forward_is_counted_in_the_summary(gateway, proxy, model_server):
    # Arrange
    _get(gateway.ports[0])
    # Act
    summary = proxy.summary()
    # Assert
    assert summary["allowed"] == {f"127.0.0.1:{model_server}": 1}


# ------------------------------------------------- exactly that target --
def test_other_loopback_port_is_refused(proxy, other_server):
    # Arrange
    req = f"CONNECT 127.0.0.1:{other_server} HTTP/1.1\r\n\r\n".encode()
    # Act
    got = _raw(proxy, req)
    # Assert
    assert got.startswith(b"HTTP/1.1 403")


def test_other_loopback_port_refusal_is_logged(proxy, other_server):
    # Arrange
    _raw(proxy, f"CONNECT 127.0.0.1:{other_server} HTTP/1.1\r\n\r\n".encode())
    # Act
    ev = json.loads((proxy.out_dir / BLOCKED_LOG).read_text().splitlines()[-1])
    # Assert
    assert (ev["host"], ev["port"]) == ("127.0.0.1", other_server)


@pytest.mark.parametrize(
    "authority",
    ["localhost:{p}", "127.1:{p}", "[::ffff:127.0.0.1]:{p}", "0x7f000001:{p}"],
)
def test_other_spellings_of_the_target_are_refused(proxy, model_server, authority):
    # Arrange
    target = authority.format(p=model_server)
    # Act
    got = _raw(proxy, f"CONNECT {target} HTTP/1.1\r\n\r\n".encode())
    # Assert
    assert got.startswith(b"HTTP/1.1 403")


def test_absolute_form_to_the_target_is_refused(proxy, model_server):
    # Arrange: plain-HTTP proxying would make the proxy an HTTP relay
    req = f"GET http://127.0.0.1:{model_server}/ HTTP/1.1\r\n\r\n".encode()
    # Act
    got = _raw(proxy, req)
    # Assert
    assert got.startswith(b"HTTP/1.1 403")


def test_forward_does_not_admit_the_internet(proxy):
    # Arrange
    req = b"CONNECT github.com:443 HTTP/1.1\r\n\r\n"
    # Act
    got = _raw(proxy, req)
    # Assert
    assert got.startswith(b"HTTP/1.1 403")


def test_client_bytes_cannot_redirect_a_forward(gateway, other_server):
    # Arrange: a client that speaks proxy protocol to the forward port
    s = socket.create_connection(("127.0.0.1", gateway.ports[0]), timeout=10)
    s.sendall(
        f"CONNECT 127.0.0.1:{other_server} HTTP/1.1\r\n\r\n"
        f"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode()
    )
    # Act: the bytes go to the MODEL server, which answers its own 501
    got = b""
    while chunk := s.recv(4096):
        got += chunk
    s.close()
    # Assert
    assert got.startswith(b"HTTP/1.0 501")


def test_refused_forward_target_closes_the_client(tmp_path, other_server):
    # Arrange: proxy WITHOUT the target -> the gateway must not relay
    p = EgressProxy(tmp_path / "s2" / "proxy.sock", tmp_path / "out2", [])
    p.start()
    loop = _Loop(
        netgw.Gateway(str(p._sock.addr), None, [(0, "127.0.0.1", other_server)])
    )
    # Act
    s = socket.create_connection(("127.0.0.1", loop.ports[0]), timeout=10)
    s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
    got = s.recv(1024)
    s.close()
    loop.stop()
    p.stop()
    # Assert
    assert got == b""


# ------------------------------------------------------------- the spec --
def _block(forward, allow=None):
    return {
        "sandbox": {
            "egress": {"allow": allow or [], "forward": forward},
            "env": {"allow": [], "model_key": "MODEL_KEY"},
            "run": {"root": "/scratch/someone/runs", "size": "1G", "after": "remove"},
        }
    }


def test_spec_forward_parses_listen_and_target():
    # Arrange
    spec = _block([{"listen": "127.0.0.1:3129", "to": "127.0.0.1:18780"}])
    # Act
    sb = parse_sandbox(spec)
    # Assert
    assert sb.egress_forward == ((3129, "127.0.0.1", 18780),)


def test_spec_forward_renders_netgw_argument():
    # Arrange
    spec = _block([{"listen": "127.0.0.1:3129", "to": "[::1]:8000"}])
    # Act
    got = parse_sandbox(spec).egress_forward_strings
    # Assert
    assert got == ["3129=[::1]:8000"]


def test_forward_alone_satisfies_the_allowlist_requirement():
    # Arrange
    spec = _block([{"listen": "127.0.0.1:3129", "to": "127.0.0.1:18780"}])
    # Act
    sb = parse_sandbox(spec)
    # Assert
    assert sb.egress_allow == ()


def test_spec_without_forward_still_parses():
    # Arrange
    spec = _block(None, allow=["pypi.org:443"])
    del spec["sandbox"]["egress"]["forward"]
    # Act
    sb = parse_sandbox(spec)
    # Assert
    assert sb.egress_forward == ()


def test_ipv4_mapped_target_is_canonicalised():
    # Arrange
    entry = {"listen": "127.0.0.1:3129", "to": "[::ffff:127.0.0.1]:18780"}
    # Act
    got = parse_forward_entry(entry)
    # Assert
    assert got == (3129, "127.0.0.1", 18780)


@pytest.mark.parametrize(
    "entry,match",
    [
        ({"listen": "127.0.0.1:3129", "to": "localhost:18780"}, "IP literal"),
        ({"listen": "127.0.0.1:3129", "to": "model.example.org:80"}, "IP literal"),
        ({"listen": "0.0.0.0:3129", "to": "127.0.0.1:18780"}, "listen must be"),
        ({"listen": "127.0.0.1:3128", "to": "127.0.0.1:18780"}, "gateway's own"),
        ({"listen": "127.0.0.1:3129", "to": "0.0.0.0:18780"}, "single host"),
        ({"listen": "127.0.0.1:3129", "to": "224.0.0.1:18780"}, "single host"),
        ({"listen": "127.0.0.1:3129", "to": "127.0.0.1:0"}, "port"),
        ({"listen": "127.0.0.1:3129", "to": "127.0.0.1"}, "IP:PORT"),
        ({"listen": "127.0.0.1:3129"}, "missing required keys"),
        ({"listen": "127.0.0.1:3129", "to": "127.0.0.1:1", "via": "x"}, "unknown"),
        ("127.0.0.1:3129=127.0.0.1:18780", "mapping"),
    ],
)
def test_bad_forward_entries_are_refused(entry, match):
    # Arrange
    # Act
    # Assert
    with pytest.raises(ValueError, match=match):
        parse_forward_entry(entry)


def test_duplicate_listen_port_is_refused():
    # Arrange
    spec = _block(
        [
            {"listen": "127.0.0.1:3129", "to": "127.0.0.1:18780"},
            {"listen": "127.0.0.1:3129", "to": "127.0.0.1:18781"},
        ]
    )
    # Act
    # Assert
    with pytest.raises(ValueError, match="used twice"):
        parse_sandbox(spec)


# ------------------------------------------------------- the gateway side --
@pytest.mark.parametrize(
    "arg,expected",
    [
        ("3129=127.0.0.1:18780", (3129, "127.0.0.1", 18780)),
        ("3129=[::1]:8000", (3129, "::1", 8000)),
    ],
)
def test_netgw_parses_forward_argument(arg, expected):
    # Arrange
    # Act
    got = netgw.parse_forward(arg)
    # Assert
    assert got == expected


@pytest.mark.parametrize(
    "arg", ["3129=localhost:18780", "3128=127.0.0.1:1", "3129=127.0.0.1", "x=1.2.3.4:5"]
)
def test_netgw_refuses_bad_forward_argument(arg):
    # Arrange
    # Act
    # Assert
    with pytest.raises(ValueError):
        netgw.parse_forward(arg)


def test_forward_port_is_never_mirrored_to_the_host(tmp_path):
    # Arrange: a /proc table in which the forward port and one agent port listen
    table = tmp_path / "tcp"
    table.write_text(
        "  sl  local_address rem_address   st\n"
        "   0: 0100007F:0C39 00000000:0000 0A\n"  # 127.0.0.1:3129 (the forward)
        "   1: 0100007F:1F90 00000000:0000 0A\n"  # 127.0.0.1:8080 (the agent's)
    )
    gw = netgw.Gateway("unused", "unused", [(3129, "127.0.0.1", 18780)])
    # Act
    ports = gw.mirrorable(netgw.loopback_listeners((str(table),)))
    # Assert
    assert ports == {8080}


def test_container_cannot_take_over_a_forward_targets_host_port(tmp_path):
    # Arrange: the tunnel is DOWN (nothing listens on the target port) and a
    # forged "listen" event asks the host to open that port as a mirror
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    target = probe.getsockname()[1]
    probe.close()
    p = EgressProxy(
        tmp_path / "s3" / "proxy.sock",
        tmp_path / "out3",
        [],
        forward=[("127.0.0.1", target)],
        ingress_path=tmp_path / "s3" / "ingress.sock",
    )
    p.start()
    log = socket.socket(socket.AF_UNIX)
    log.connect(p._sock.addr)
    log.sendall(
        b"STXLOG\n" + json.dumps({"event": "listen", "port": target}).encode() + b"\n"
    )
    deadline = time.monotonic() + 5
    while target not in p.mirror_refused and time.monotonic() < deadline:
        time.sleep(0.05)
    # Act
    reachable = socket.socket().connect_ex(("127.0.0.1", target)) == 0
    log.close()
    p.stop()
    # Assert
    assert target in p.mirror_refused and not reachable


# ------------------------------------------------ host-side preflights --
def _cfg(forward):
    from scitex_agent_container.config import AgentConfig

    return AgentConfig(
        name="sealed-f",
        runtime="tui",
        workdir="/w",
        sandbox=parse_sandbox(_block(forward)),
    )


@pytest.mark.parametrize(
    "url,expected",
    [
        ("http://127.0.0.1:3129/v1", "http://127.0.0.1:18780/v1"),
        (
            "http://127.0.0.1:3129/v1/chat/completions",
            "http://127.0.0.1:18780/v1/chat/completions",
        ),
        ("http://127.0.0.1:3130/v1", "http://127.0.0.1:3130/v1"),
        ("https://opencode.ai/zen/go/v1", "https://opencode.ai/zen/go/v1"),
    ],
)
def test_host_probe_uses_the_forward_target(url, expected):
    # Arrange: the key-liveness preflight runs on the HOST, where 3129 is not
    from scitex_agent_container._sandbox._spec import host_view_url

    cfg = _cfg([{"listen": "127.0.0.1:3129", "to": "127.0.0.1:18780"}])
    # Act
    got = host_view_url(cfg, url)
    # Assert
    assert got == expected


def test_host_probe_url_is_unchanged_without_a_sandbox():
    # Arrange
    from scitex_agent_container._sandbox._spec import host_view_url
    from scitex_agent_container.config import AgentConfig

    cfg = AgentConfig(name="plain", runtime="tui", workdir="/w")
    # Act
    got = host_view_url(cfg, "http://127.0.0.1:3129/v1")
    # Assert
    assert got == "http://127.0.0.1:3129/v1"
