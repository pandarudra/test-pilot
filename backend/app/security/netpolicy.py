"""The single definition of "which network destinations may a browser we run reach".

Everything that decides about an address goes through here: the up-front URL check (url_guard), and the egress
proxy that every browser connection passes through (egress_proxy). The decision is always made on the *IP address
that is about to be connected to*, never on the text of a URL. URL syntax tricks (decimal, octal or hex IPs,
IPv4-mapped IPv6, odd Unicode, credentials in the authority) therefore cannot matter: whatever the host string is,
it is resolved once, every answer is checked, and the connection goes to one of the checked answers.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

IP = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[list[str]]]

# Cloud metadata services reachable by name. Their addresses are blocked below as well; the name check just
# fails fast and does not depend on DNS.
BLOCKED_HOSTS = frozenset({"metadata.google.internal", "metadata", "instance-data", "instance-data.ec2.internal"})

# Never reachable, not even with allow_private: they have no legitimate use for testing a website and several are
# cloud metadata or credential endpoints (169.254.169.254, 100.100.100.200, 192.0.0.192, fd00:ec2::254).
_ALWAYS_BLOCKED = [
    (ipaddress.ip_network(n), why)
    for n, why in (
        ("0.0.0.0/8", "unspecified"),
        ("100.64.0.0/10", "shared_address_space"),  # includes Alibaba metadata 100.100.100.200
        ("169.254.0.0/16", "link_local"),  # includes 169.254.169.254, the AWS/GCP/Azure metadata address
        ("192.0.0.0/24", "reserved"),  # includes Oracle metadata 192.0.0.192
        ("198.18.0.0/15", "benchmarking"),
        ("224.0.0.0/4", "multicast"),
        ("240.0.0.0/4", "reserved"),  # includes 255.255.255.255
        ("::/128", "unspecified"),
        ("fd00:ec2::/32", "metadata"),  # AWS IMDS over IPv6
        ("fe80::/10", "link_local"),
        ("ff00::/8", "multicast"),
        ("100::/64", "discard"),
        ("2001::/32", "teredo"),  # tunnels IPv4 inside IPv6: the embedded address is not ours to vouch for
        ("2002::/16", "6to4"),  # same
    )
]
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class EgressDenied(Exception):
    """A destination the policy refuses. `code` is machine-readable; `detail` is for humans and never holds secrets."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class EgressPolicy:
    # Local development: allow loopback and RFC 1918 / ULA addresses. Never lifts the always-blocked list above.
    allow_private: bool = False
    # ws:// upgrades through the proxy. (wss:// is an opaque TLS tunnel and cannot be told apart from https.)
    allow_websockets: bool = False
    # (ip, port) pairs reachable whatever their class: the site's own test fixture, TestPilot's own report server.
    # Never settable from the environment.
    allow_exact: frozenset[tuple[str, int]] = field(default_factory=frozenset)


def ip_block_reason(ip: IP, allow_private: bool = False) -> str | None:
    """Why this address is refused, or None if it is a public (or, with allow_private, a private) address."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:  # ::ffff:127.0.0.1 is 127.0.0.1
            return ip_block_reason(ip.ipv4_mapped, allow_private)
        if ip in _NAT64:  # a NAT64 gateway would translate 64:ff9b::7f00:1 to 127.0.0.1
            return ip_block_reason(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF), allow_private)
    for net, why in _ALWAYS_BLOCKED:
        if ip.version == net.version and ip in net:
            return why
    if ip.is_loopback or ip.is_private:
        return None if allow_private else ("loopback" if ip.is_loopback else "private")
    return None if ip.is_global else "reserved"


async def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise EgressDenied("unresolvable", f"could not resolve '{host}'") from exc
    # Dedupe, IPv4 first (what Chrome would try first, and it keeps the pin deterministic).
    ips = list(dict.fromkeys(i[4][0].split("%")[0] for i in infos))
    return sorted(ips, key=lambda a: ":" in a)


def clean_host(host: str) -> str:
    """Lower-case, no trailing dot, and nothing that is not a plausible host. Raises EgressDenied("malformed")."""
    h = host.strip().lower().rstrip(".")
    if not h or len(h) > 255 or any(c in h for c in " \t\r\n\x00/\\@%#?"):
        raise EgressDenied("malformed", "host is empty or contains characters that are not allowed in a host")
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    return h


async def resolve_safely(
    host: str, port: int, policy: EgressPolicy, resolver: Resolver | None = None
) -> list[str]:
    """Resolve once and return the addresses that may be connected to. If ANY answer is refused the whole
    destination is refused: a name that is public for one lookup and internal for the next is exactly what
    DNS rebinding looks like, and only the checked answers are ever connected to."""
    h = clean_host(host)
    if not 0 < port < 65536:
        raise EgressDenied("malformed", f"port {port} is out of range")
    if h in BLOCKED_HOSTS or h.endswith(".internal"):
        raise EgressDenied("host_blocked", f"host '{h}' is blocked")
    ips = await (resolver or system_resolver)(h, port)
    if not ips:
        raise EgressDenied("unresolvable", f"could not resolve '{h}'")
    for raw in ips:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise EgressDenied("unresolvable", f"resolver returned a non-address for '{h}'") from exc
        if (raw, port) in policy.allow_exact:
            continue
        reason = ip_block_reason(ip, policy.allow_private)
        if reason:
            hint = " Set ALLOW_PRIVATE_TARGETS=true to test local sites." if reason in ("loopback", "private") else ""
            raise EgressDenied(f"ip_{reason}", f"'{h}' resolves to a non-public address ({raw}, {reason.replace('_', ' ')}).{hint}")
    return ips
