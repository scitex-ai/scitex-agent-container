"""The in-container gateway: pure parsing, and ``--forward`` end to end.

Forward tests (``spec.sandbox.egress.forward``) use real sockets, a real HTTP
server, the real host proxy and the real gateway forward code on a real event
loop (no mocks); only the namespace is absent (the forward listens on an
ephemeral loopback port). Security properties asserted: the forward reaches
EXACTLY its target and the proxy logs it; another port on the same address,
other spellings of the address and absolute-form requests are refused; client
bytes cannot redirect a forward; a forward target's host port is never
mirrored. The live sealed path: tests/integration/test_sandbox_exec_live_forward.py.
"""

from __future__ import annotations

import asyncio
import http.server
import json
import socket
import struct
import threading
import time
import urllib.request

import pytest

from scitex_agent_container._sandbox import netgw
from scitex_agent_container._sandbox._proxy import ALLOWED_LOG, BLOCKED_LOG, EgressProxy


def _dns_query(name: str, qid: int = 0x1234) -> bytes:
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    return (
        struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0) + q + struct.pack("!HH", 1, 1)
    )


def _syn(dst: str = "140.82.112.3", dport: int = 443) -> bytes:
    tcp = struct.pack("!HHIIBBHHH", 40000, dport, 1000, 0, 5 << 4, 0x02, 65535, 0, 0)
    ip = struct.pack(
        "!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0, 64, 6, 0,
        socket.inet_aton("10.0.2.15"), socket.inet_aton(dst),
    )  # fmt: skip
    return ip + tcp


def test_dns_qname_reads_the_question():
    # Arrange
    q = _dns_query("github.com")
    # Act
    got = netgw.dns_qname(q)
    # Assert
    assert got == "github.com (qtype 1)"


def test_nxdomain_reply_keeps_id_and_sets_rcode():
    # Arrange
    q = _dns_query("github.com")
    # Act
    reply = netgw.dns_nxdomain(q)
    # Assert
    assert struct.unpack("!HH", reply[:4]) == (0x1234, 0x8183)


def test_syn_is_parsed_with_destination():
    # Arrange
    pkt = _syn()
    # Act
    p = netgw.parse_packet(pkt)
    # Assert
    assert (p["dst"], p["dport"], p["tcp_flags"]) == ("140.82.112.3", 443, 0x02)


def test_rst_answers_from_the_destination():
    # Arrange
    p = netgw.parse_packet(_syn())
    # Act
    rst = netgw.parse_packet(netgw.tcp_rst(p))
    # Assert
    assert (rst["src"], rst["sport"], rst["tcp_flags"]) == ("140.82.112.3", 443, 0x14)


def test_loopback_listeners_from_proc_tables(tmp_path):
    # Arrange
    table = tmp_path / "tcp"
    table.write_text(
        "  sl  local_address rem_address   st\n"
        "   0: 0100007F:1F90 00000000:0000 0A\n"  # 127.0.0.1:8080 LISTEN
        "   1: 0F02000A:01BB 0300528C:01BB 01\n"  # established, not loopback
        "   2: 00000000:2328 00000000:0000 0A\n"  # 0.0.0.0:9000 LISTEN
    )
    # Act
    ports = netgw.loopback_listeners((str(table),))
    # Assert
    assert ports == {8080, 9000}


def test_loopback_nameservers_keeps_only_loopback(tmp_path):
    # Arrange
    rc = tmp_path / "resolv.conf"
    rc.write_text("nameserver 127.0.0.53\nnameserver 8.8.8.8\n")
    # Act
    got = netgw.loopback_nameservers(str(rc))
    # Assert
    assert got == ["127.0.0.53"]


# ----------------------------------------------------------- --forward --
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
    # The gateway closes at once. Whether the client then reads an end or a
    # reset depends on which of the two sides is faster; both mean that
    # nothing was relayed. A timeout would still fail this test.
    s = socket.create_connection(("127.0.0.1", loop.ports[0]), timeout=10)
    try:
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
        got = s.recv(1024)
    except (ConnectionResetError, BrokenPipeError):
        got = b""
    s.close()
    loop.stop()
    p.stop()
    # Assert
    assert got == b""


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
