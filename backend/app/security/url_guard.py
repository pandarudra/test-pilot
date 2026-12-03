"""Up-front validation of every URL TestPilot is told to open.

This is the first of several layers, and it is not the one that enforces the policy. The decision logic lives in
netpolicy.py; the layer that actually stops a hostile page is the egress proxy every browser connection goes through
(egress_proxy.py), because only the proxy sees redirects, subresources, WebSockets and DNS answers at connection time.
check_url() exists to refuse a bad target early with a clear message instead of a confusing browser error.
"""

from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from app.config import settings
from app.security.netpolicy import EgressDenied, EgressPolicy, resolve_safely

ALLOWED_SCHEMES = {"http", "https"}


class UnsafeURLError(ValueError):
    pass


@dataclass(frozen=True)
class Target:
    url: str
    host: str
    ip: str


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
    try:
        port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise UnsafeURLError("URL has an invalid port.") from exc
    try:
        ips = await resolve_safely(host, port, EgressPolicy(allow_private=allow_private))
    except EgressDenied as exc:
        raise UnsafeURLError(exc.detail if exc.code != "host_blocked" else f"Host '{host}' is blocked.") from exc
    return Target(url=url.strip(), host=host, ip=ips[0])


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
