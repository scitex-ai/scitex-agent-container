"""In-container egress gateway of a sealed run. Runs INSIDE apptainer only.

    unshare --user --map-current-user --net --keep-caps \\
        python3 -I netgw.py --sock P --ingress I -- CMD...

The container already has ``--net --network none`` (loopback only). This
process sits in a further private user+network namespace in which it holds
CAP_NET_ADMIN (and nothing outside it). Before starting CMD it:

* brings up ``lo`` and a TUN device ``tun0`` carrying the default IPv4 (and,
  when possible, IPv6) route, so EVERY direct packet (raw sockets, clients
  that ignore HTTP(S)_PROXY) lands here: it is logged (dst, port, proto) and a
  TCP SYN is answered with RST, so a direct connect fails at once with
  ECONNREFUSED instead of hanging. Nothing is ever forwarded from the TUN.
* serves 127.0.0.1:3128 / [::1]:3128 and relays each connection over the
  unix socket ``--sock`` to the HOST's allowlisting CONNECT proxy
  (``scitex_agent_container._sandbox._proxy``) — the only way out.
* with ``--forward LPORT=IP:PORT`` (``spec.sandbox.egress.forward``), also
  serves 127.0.0.1:LPORT and carries each connection to that ONE fixed
  target by sending ``CONNECT IP:PORT`` over the same unix socket; the host
  proxy decides and logs as for any tunnel. The client speaks plain HTTP to
  loopback (127.0.0.1 is in NO_PROXY) and never chooses the target. A
  forward listener is never mirrored back to the host.
* answers DNS on the loopback nameservers of /etc/resolv.conf with NXDOMAIN
  and logs each query name (proxied clients never resolve: the host proxy
  resolves allowlisted names itself).
* MIRRORS loopback listeners to the host: every TCP port CMD's tree listens
  on (127.0.0.1 / ::1 / any) is reported to the host, which opens the same
  port on the HOST's 127.0.0.1 and relays each connection back in through
  the unix socket ``--ingress`` (served here). Host-side control planes that
  talk to an agent over loopback (e.g. a TUI's RPC socket) keep working; the
  mirror is inbound-only and can never carry egress.

Every event goes to the host proxy over ``--sock`` (first line ``STXLOG``);
the host writes it OUTSIDE every container mount.

CMD runs with the ambient capability set cleared, no_new_privs set, and the
proxy variables exported; this process is non-dumpable so CMD can neither
ptrace it nor read its fds. Exit status = CMD's (97 = network setup failed,
98 = gateway failed).

Stdlib only: it runs on the image's ``python3 -I``.
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import fcntl
import json
import os
import signal
import socket
import struct
import sys
import time

PROXY_PORT = 3128
TUN_NAME = b"tun0"
TUN_V4 = "10.0.2.15"
TUN_V6 = "fd00:5e:9::15"
MAX_EVENTS = 20_000
MIRROR_POLL_S = 0.25

# ioctl numbers / flags (linux; x86_64 and aarch64 share these)
TUNSETIFF = 0x400454CA
IFF_TUN, IFF_NO_PI = 0x0001, 0x1000
SIOCSIFFLAGS, SIOCGIFFLAGS = 0x8914, 0x8913
SIOCSIFADDR, SIOCSIFNETMASK = 0x8916, 0x891C
SIOCGIFINDEX, SIOCADDRT = 0x8933, 0x890B
IFF_UP, IFF_RUNNING = 0x1, 0x40
RTF_UP = 0x1
PR_SET_PDEATHSIG, PR_SET_DUMPABLE = 1, 4
PR_SET_NO_NEW_PRIVS = 38
PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL = 47, 4
libc = ctypes.CDLL(None, use_errno=True)


def _prctl(*args: int) -> None:
    if libc.prctl(*[ctypes.c_ulong(a) for a in args]) != 0:
        raise OSError(ctypes.get_errno(), f"prctl{args}")


def _now() -> str:
    t = time.time()
    return (
        time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t))
        + f".{int(t * 1000) % 1000:03d}Z"
    )


# ------------------------------------------------------------- link setup --
def _ifreq_flags(sock, name: bytes, flags: int | None = None) -> int:
    if flags is None:
        res = fcntl.ioctl(sock, SIOCGIFFLAGS, struct.pack("16sH22x", name, 0))
        return struct.unpack("16sH22x", res)[1]
    fcntl.ioctl(sock, SIOCSIFFLAGS, struct.pack("16sH22x", name, flags))
    return flags


def _sockaddr_in(ip: str) -> bytes:
    return struct.pack("HH4s8x", socket.AF_INET, 0, socket.inet_aton(ip))


def setup_links() -> tuple[int, dict]:
    """lo up; tun0 up with the default v4 (+ v6 when possible) route."""
    s4 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    _ifreq_flags(s4, b"lo", _ifreq_flags(s4, b"lo") | IFF_UP)
    tun = os.open("/dev/net/tun", os.O_RDWR)
    fcntl.ioctl(tun, TUNSETIFF, struct.pack("16sH22x", TUN_NAME, IFF_TUN | IFF_NO_PI))
    fcntl.ioctl(
        s4, SIOCSIFADDR, struct.pack("16s16s8x", TUN_NAME, _sockaddr_in(TUN_V4))
    )
    fcntl.ioctl(
        s4,
        SIOCSIFNETMASK,
        struct.pack("16s16s8x", TUN_NAME, _sockaddr_in("255.255.255.0")),
    )
    _ifreq_flags(s4, TUN_NAME, _ifreq_flags(s4, TUN_NAME) | IFF_UP | IFF_RUNNING)
    dev = ctypes.create_string_buffer(TUN_NAME)
    zero = _sockaddr_in("0.0.0.0")
    rt = struct.pack(
        "@L16s16s16sHhLPhPLLH0L",
        0,
        zero,
        zero,
        zero,
        RTF_UP,
        0,
        0,
        0,
        0,
        ctypes.addressof(dev),
        0,
        0,
        0,
    )
    fcntl.ioctl(s4, SIOCADDRT, rt)
    info = {"tun": TUN_NAME.decode(), "v4_default_route": True}
    try:  # IPv6 is optional: with no v6 route at all, v6 is blocked anyway.
        s6 = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        idx = struct.unpack(
            "16si20x", fcntl.ioctl(s4, SIOCGIFINDEX, struct.pack("16s24x", TUN_NAME))
        )[1]
        addr = socket.inet_pton(socket.AF_INET6, TUN_V6)
        fcntl.ioctl(s6, SIOCSIFADDR, struct.pack("16sIi", addr, 64, idx))
        any6 = bytes(16)
        fcntl.ioctl(
            s6,
            SIOCADDRT,
            struct.pack(
                "@16s16s16sIHHILIi", any6, any6, any6, 0, 0, 0, 1, 0, RTF_UP, idx
            ),
        )
        info["v6_default_route"] = True
    except OSError as exc:
        info["v6_default_route"] = False
        info["v6_error"] = str(exc)
    return tun, info


def _load_sibling(name: str):
    """Load ``<this dir>/<name>.py`` (netgw runs by path under ``-I``)."""
    import importlib.util

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py")
    spec = importlib.util.spec_from_file_location("_sac_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_wire = _load_sibling("netgw_wire")
PROTO_NAMES = _wire.PROTO_NAMES
dns_qname, dns_nxdomain = _wire.dns_qname, _wire.dns_nxdomain
parse_packet, tcp_rst = _wire.parse_packet, _wire.tcp_rst
loopback_listeners = _wire.loopback_listeners
loopback_nameservers = _wire.loopback_nameservers


async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        while data := await r.read(65_536):
            w.write(data)
            await w.drain()
        if w.can_write_eof():
            w.write_eof()
    except (ConnectionError, OSError):
        pass


def parse_forward(spec: str) -> tuple[int, str, int]:
    """``LPORT=IP:PORT`` (IPv6 as ``[ip]:port``) -> ``(lport, ip, port)``.

    Re-checked here (the spec parser validated it already): the listen port
    is never the relay's own, and the target is an IP literal, never a name.
    """
    lport, sep, target = spec.partition("=")
    if target.startswith("["):
        host, _, rest = target[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    else:
        host, _, port = target.rpartition(":")
    ok = bool(sep and lport.isdigit() and port.isdigit() and host)
    if ok:
        try:
            socket.inet_pton(socket.AF_INET6 if ":" in host else socket.AF_INET, host)
        except OSError:
            ok = False
    if not ok or not 0 < int(lport) < 65536 or not 0 < int(port) < 65536:
        raise ValueError(f"--forward wants LPORT=IP:PORT with an IP literal: {spec!r}")
    if int(lport) == PROXY_PORT:
        raise ValueError(f"--forward: port {PROXY_PORT} is the proxy relay's own")
    return int(lport), host, int(port)


def connect_line(host: str, port: int) -> bytes:
    """The CONNECT request a forward sends for its fixed target."""
    auth = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    return f"CONNECT {auth} HTTP/1.1\r\nHost: {auth}\r\n\r\n".encode()


# ------------------------------------------------------------------ main --
class Gateway:
    def __init__(
        self,
        sock_path: str,
        ingress_path: str | None,
        forwards: list[tuple[int, str, int]] | tuple = (),
    ):
        self.sock_path = sock_path
        self.ingress_path = ingress_path
        #: [(lport, ip, port)] — fixed plain-TCP forwards through the proxy
        self.forwards = list(forwards)
        self.log_writer: asyncio.StreamWriter | None = None
        self.n_events = 0
        self.mirrored: set[int] = set()

    def event(self, **ev) -> None:
        self.n_events += 1
        if self.n_events > MAX_EVENTS:
            if self.n_events != MAX_EVENTS + 1:
                return
            ev = {"event": "log_truncated", "after": MAX_EVENTS}
        ev.setdefault("t", _now())
        self.log_writer.write((json.dumps(ev) + "\n").encode())

    def on_tun(self, fd: int) -> None:
        try:
            pkt = os.read(fd, 65_535)
        except BlockingIOError:
            return
        p = parse_packet(pkt)
        if p is None:
            return
        if p["proto"] == 6:
            flags = p.get("tcp_flags", 0)
            if not (flags & 0x02) or (flags & 0x10):  # log/answer SYNs only
                return
            self.event(
                event="blocked",
                via="direct",
                proto="tcp",
                host=p["dst"],
                port=p["dport"],
            )
            os.write(fd, tcp_rst(p))
        elif p["proto"] == 17 and p.get("dport") == 53:
            self.event(
                event="blocked",
                via="dns",
                proto="udp",
                host=p["dst"],
                port=53,
                qname=dns_qname(p["l4"][8:]),
            )
        elif p["proto"] == 58 and p["l4"] and p["l4"][0] in (133, 135, 143):
            return  # IPv6 neighbour/router solicitation, MLD: link noise
        else:
            self.event(
                event="blocked",
                via="direct",
                proto=PROTO_NAMES.get(p["proto"], str(p["proto"])),
                host=p["dst"],
                port=p.get("dport"),
            )

    async def relay_out(self, cr, cw) -> None:
        """127.0.0.1:3128 -> host proxy (the one way out)."""
        try:
            ur, uw = await asyncio.open_unix_connection(self.sock_path)
        except OSError as exc:
            self.event(event="error", via="relay", error=str(exc))
            cw.close()
            return
        await asyncio.gather(_pipe(cr, uw), _pipe(ur, cw))
        for w in (cw, uw):
            w.close()

    async def forward(self, cr, cw, host: str, port: int) -> None:
        """127.0.0.1:<lport> -> ``CONNECT host:port`` at the host proxy -> pipe.

        The target is fixed per listener; the client's bytes are relayed only
        after the proxy answered 200, so nothing it sends can pick another.
        """
        try:
            ur, uw = await asyncio.open_unix_connection(self.sock_path)
            uw.write(connect_line(host, port))
            await uw.drain()
            head = await ur.readuntil(b"\r\n\r\n")
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as e:
            self.event(event="error", via="forward", host=host, port=port, error=str(e))
            cw.close()
            return
        if not head.startswith((b"HTTP/1.1 200 ", b"HTTP/1.0 200 ")):
            for w in (cw, uw):
                w.close()
            return
        await asyncio.gather(_pipe(cr, uw), _pipe(ur, cw))
        for w in (cw, uw):
            w.close()

    async def start_forwards(self) -> list:
        """One 127.0.0.1 listener per ``--forward``; reported as ``forward_up``."""
        servers = []
        for lport, host, port in self.forwards:
            servers.append(
                await asyncio.start_server(
                    lambda r, w, h=host, p=port: self.forward(r, w, h, p),
                    "127.0.0.1",
                    lport,
                )
            )
            self.event(event="forward_up", listen=lport, host=host, port=port)
        return servers

    async def relay_in(self, cr, cw) -> None:
        """Host mirror -> a loopback listener of CMD's tree (inbound only)."""
        try:
            first = await cr.readline()
            verb, _, port = first.decode("ascii", "replace").strip().partition(" ")
            if verb != "FWD" or not port.isdigit() or int(port) not in self.mirrored:
                cw.close()
                return
            ur, uw = await asyncio.open_connection("127.0.0.1", int(port))
        except (OSError, ValueError):
            cw.close()
            return
        await asyncio.gather(_pipe(cr, uw), _pipe(ur, cw))
        for w in (cw, uw):
            w.close()

    def mirrorable(self, listening: set[int]) -> set[int]:
        """Listeners of CMD's tree to mirror: never the gateway's own ports."""
        return listening - {PROXY_PORT} - {lport for lport, _, _ in self.forwards}

    async def watch_listeners(self) -> None:
        while True:
            now = self.mirrorable(loopback_listeners())
            for port in sorted(now - self.mirrored):
                self.event(event="listen", port=port)
            for port in sorted(self.mirrored - now):
                self.event(event="unlisten", port=port)
            self.mirrored = now
            await asyncio.sleep(MIRROR_POLL_S)

    async def _dns_stubs(self, loop) -> None:
        gw = self

        class Dns(asyncio.DatagramProtocol):
            ns = ""

            def connection_made(self, transport):
                self.t = transport

            def datagram_received(self, data, addr):
                gw.event(
                    event="blocked",
                    via="dns",
                    proto="udp",
                    host=self.ns,
                    port=53,
                    qname=dns_qname(data),
                )
                reply = dns_nxdomain(data)
                if reply:
                    self.t.sendto(reply, addr)

        for ns in loopback_nameservers():
            proto = Dns()
            proto.ns = ns
            try:
                await loop.create_datagram_endpoint(
                    lambda p=proto: p,
                    local_addr=(ns, 53),
                    family=socket.AF_INET6 if ":" in ns else socket.AF_INET,
                )
            except OSError as exc:
                self.event(event="error", via="dns_stub", host=ns, error=str(exc))

    async def run(self, cmd: list[str], tun: int, info: dict) -> int:
        loop = asyncio.get_running_loop()
        _, self.log_writer = await asyncio.open_unix_connection(self.sock_path)
        self.log_writer.write(b"STXLOG\n")
        self.event(event="gateway_up", **info)
        os.set_blocking(tun, False)
        loop.add_reader(tun, self.on_tun, tun)
        servers = [await asyncio.start_server(self.relay_out, "127.0.0.1", PROXY_PORT)]
        try:
            servers.append(
                await asyncio.start_server(self.relay_out, "::1", PROXY_PORT)
            )
        except OSError:
            pass
        servers += await self.start_forwards()
        watcher = None
        if self.ingress_path:
            try:
                os.unlink(self.ingress_path)
            except FileNotFoundError:
                pass
            servers.append(
                await asyncio.start_unix_server(self.relay_in, path=self.ingress_path)
            )
            watcher = asyncio.ensure_future(self.watch_listeners())
        await self._dns_stubs(loop)

        proxy = f"http://127.0.0.1:{PROXY_PORT}"
        env = dict(os.environ)  # the CONTAINER env (already sealed), not the host's
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            env[k] = proxy
        env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"
        for k in ("ALL_PROXY", "all_proxy"):
            env.pop(k, None)

        def child_setup():
            _prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0)
            _prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
            _prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)

        proc = await asyncio.create_subprocess_exec(
            *cmd, env=env, preexec_fn=child_setup
        )
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            loop.add_signal_handler(sig, proc.send_signal, sig)
        rc = await proc.wait()
        if watcher is not None:
            watcher.cancel()
        self.event(event="gateway_down", child_exit=rc)
        await self.log_writer.drain()
        self.log_writer.close()
        for s in servers:
            s.close()
        return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sock", required=True, help="host proxy unix socket")
    ap.add_argument(
        "--ingress", default="", help="unix socket served for the loopback mirror"
    )
    ap.add_argument(
        "--forward",
        action="append",
        default=[],
        type=parse_forward,
        help="LPORT=IP:PORT: serve 127.0.0.1:LPORT, carried by CONNECT IP:PORT "
        "through the host proxy (repeatable)",
    )
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("no command")
    _prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    try:
        tun, info = setup_links()
    except OSError as exc:
        sys.stderr.write(f"[sac-netgw] network setup failed: {exc}\n")
        return 97
    try:
        gw = Gateway(a.sock, a.ingress or None, a.forward)
        return asyncio.run(gw.run(cmd, tun, info))
    except OSError as exc:
        sys.stderr.write(f"[sac-netgw] gateway failed: {exc}\n")
        return 98


if __name__ == "__main__":
    sys.exit(main())
