"""SSRF protection for every URL TestPilot points a browser at.

check_url() resolves the host and rejects anything that is not a public address.
The resolved IP is handed to the browser (Chrome --host-resolver-rules) so a DNS
rebinding answer at navigation time cannot swap in an internal address.

ponytail: only the target host is pinned. Third-party subresources the page loads
resolve normally inside Chrome; route the browser through an egress proxy that
enforces the same rules if that matters for your deployment.
"""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from app.config import settings

ALLOWED_SCHEMES = {"http", "https"}
# Metadata endpoints that are not caught by is_link_local / is_private.
_BLOCKED_HOSTS = {"metadata.google.internal", "metadata", "instance-data"}


class UnsafeURLError(ValueError):
    pass


@dataclass(frozen=True)
class Target:
    url: str
    host: str
    ip: str


def _ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_private: bool) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    # Never allowed, even for local development: link-local covers 169.254.169.254 (cloud metadata).
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False
    if ip.is_global:
        return True
    return allow_private and (ip.is_loopback or ip.is_private)


def _parse(url: str):
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURLError(f"Unsupported URL scheme '{parts.scheme}'. Use http or https.")
    if parts.username or parts.password:
        raise UnsafeURLError("URLs with embedded credentials are not allowed.")
    if not parts.hostname:
        raise UnsafeURLError("URL has no host.")
    return parts


async def check_url(url: str, allow_private: bool | None = None) -> Target:
    """Validate scheme/host and resolve DNS; raise UnsafeURLError if the target is not allowed."""
    allow_private = settings.allow_private_targets if allow_private is None else allow_private
    parts = _parse(url)
    host = parts.hostname.lower()  # type: ignore[union-attr]
    if host in _BLOCKED_HOSTS:
        raise UnsafeURLError(f"Host '{host}' is blocked.")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Could not resolve host '{host}'.") from exc
    ips = {info[4][0] for info in infos}
    if not ips:
        raise UnsafeURLError(f"Could not resolve host '{host}'.")
    for raw in ips:
        if not _ip_allowed(ipaddress.ip_address(raw.split("%")[0]), allow_private):
            hint = "" if allow_private else " Set ALLOW_PRIVATE_TARGETS=true to test local sites."
            raise UnsafeURLError(f"'{host}' resolves to a non-public address ({raw}).{hint}")
    # Prefer IPv4 for the pin; any of them passed the check.
    ip = min(ips, key=lambda a: ":" in a)
    return Target(url=url.strip(), host=host, ip=ip)


def normalize_url(url: str) -> str:
    """Canonical form used to de-duplicate pages: no fragment, no query, no default port, no trailing slash."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    netloc = host if port in (None, 80 if scheme == "http" else 443) else f"{host}:{port}"
    path = parts.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    return urlunsplit((scheme, netloc, path, "", ""))


def same_site(url: str, base_url: str) -> bool:
    a, b = urlsplit(url), urlsplit(base_url)
    return (a.hostname or "").lower() == (b.hostname or "").lower() and a.scheme in ALLOWED_SCHEMES
