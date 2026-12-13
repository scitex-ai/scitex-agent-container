"""Pure wire and /proc parsing of the sealed-run gateway (stdlib only).

Split out of :mod:`.netgw`, which loads this file BY PATH from its own
directory (it runs as ``python3 -I <dir>/netgw.py``, so no package import).
No side effects at import.
"""

from __future__ import annotations

import socket
import struct

PROTO_NAMES = {1: "icmp", 6: "tcp", 17: "udp", 58: "icmpv6"}
#: /proc/net/tcp{,6} local addresses that are reachable over loopback.
_LOOPBACK_HEX = {
    "0100007F",
    "00000000",
    "00000000000000000000000001000000",
    "00000000000000000000000000000000",
}


# --------------------------------------------------------- packet parsing --
def _csum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def dns_qname(payload: bytes) -> str | None:
    """Query name of a DNS message (``name (qtype N)``), or None."""
    try:
        i, labels = 12, []
        while payload[i]:
            n = payload[i]
            if n & 0xC0:
                return None
            labels.append(payload[i + 1 : i + 1 + n].decode("ascii", "replace"))
            i += 1 + n
        qtype = struct.unpack("!H", payload[i + 1 : i + 3])[0]
        return ".".join(labels) + f" (qtype {qtype})"
    except (IndexError, struct.error):
        return None


def dns_nxdomain(query: bytes) -> bytes | None:
    """NXDOMAIN reply echoing the question; None if ``query`` is not a query."""
    if len(query) < 12:
        return None
    qid, flags, qd = struct.unpack("!HHH", query[:6])
    if flags & 0x8000:
        return None
    i = 12
    for _ in range(qd):
        while i < len(query) and query[i]:
            i += 1 + query[i]
        i += 5
    rflags = 0x8000 | (flags & 0x7900) | 0x0080 | 3
    return struct.pack("!HHHHHH", qid, rflags, qd, 0, 0, 0) + query[12:i]


def parse_packet(pkt: bytes) -> dict | None:
    """IP packet -> {'ver','proto','src','dst','sport','dport','tcp_flags','seq','l4'}."""
    if not pkt:
        return None
    ver = pkt[0] >> 4
    if ver == 4 and len(pkt) >= 20:
        ihl = (pkt[0] & 0xF) * 4
        proto = pkt[9]
        src = socket.inet_ntop(socket.AF_INET, pkt[12:16])
        dst = socket.inet_ntop(socket.AF_INET, pkt[16:20])
        l4 = pkt[ihl:]
    elif ver == 6 and len(pkt) >= 40:
        proto = pkt[6]
        src = socket.inet_ntop(socket.AF_INET6, pkt[8:24])
        dst = socket.inet_ntop(socket.AF_INET6, pkt[24:40])
        l4 = pkt[40:]  # extension headers are not walked (reported as their proto)
    else:
        return None
    out = {"ver": ver, "proto": proto, "src": src, "dst": dst, "l4": l4}
    if proto in (6, 17) and len(l4) >= 8:
        out["sport"], out["dport"] = struct.unpack("!HH", l4[:4])
    if proto == 6 and len(l4) >= 20:
        out["seq"] = struct.unpack("!I", l4[4:8])[0]
        out["tcp_flags"] = l4[13]
    return out


def tcp_rst(p: dict) -> bytes:
    """RST|ACK answering a SYN, as if sent by the destination."""
    ack = (p["seq"] + 1) & 0xFFFFFFFF
    tcp = struct.pack(
        "!HHIIBBHHH", p["dport"], p["sport"], 0, ack, 5 << 4, 0x14, 0, 0, 0
    )
    if p["ver"] == 4:
        src, dst = socket.inet_aton(p["dst"]), socket.inet_aton(p["src"])
        pseudo = src + dst + struct.pack("!BBH", 0, 6, len(tcp))
        tcp = tcp[:16] + struct.pack("!H", _csum(pseudo + tcp)) + tcp[18:]
        ip = struct.pack(
            "!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0, 64, 6, 0, src, dst
        )
        ip = ip[:10] + struct.pack("!H", _csum(ip)) + ip[12:]
        return ip + tcp
    src = socket.inet_pton(socket.AF_INET6, p["dst"])
    dst = socket.inet_pton(socket.AF_INET6, p["src"])
    pseudo = src + dst + struct.pack("!I3xB", len(tcp), 6)
    tcp = tcp[:16] + struct.pack("!H", _csum(pseudo + tcp)) + tcp[18:]
    return struct.pack("!IHBB16s16s", 6 << 28, len(tcp), 6, 64, src, dst) + tcp


def loopback_listeners(tables=("/proc/net/tcp", "/proc/net/tcp6")) -> set[int]:
    """TCP ports in LISTEN state reachable over this netns' loopback."""
    ports: set[int] = set()
    for path in tables:
        try:
            with open(path) as fh:
                lines = fh.read().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) < 4 or parts[3] != "0A":
                continue
            addr, _, port = parts[1].partition(":")
            if addr.upper() in _LOOPBACK_HEX:
                ports.add(int(port, 16))
    return ports


def loopback_nameservers(path: str = "/etc/resolv.conf") -> list[str]:
    out = []
    try:
        with open(path) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return out
    for line in lines:
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            if parts[1].startswith("127.") or parts[1] == "::1":
                out.append(parts[1])
    return out
