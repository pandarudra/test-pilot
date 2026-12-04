"""A filtering forward proxy that every browser connection goes through.

Why a proxy: checking a URL before navigation (url_guard) cannot see redirects, subresources, fetch()/XHR,
WebSockets, service workers or DNS answers that change between the check and the connection. All of those become
a TCP connection that the proxy is asked to open, so the proxy is the one place where the policy can be enforced
for all of them. For each request it:

1. parses the destination (CONNECT host:port for HTTPS and wss://, an absolute http:// URI for plain HTTP, ws://);
2. resolves the host *itself*, once, and checks every answer with netpolicy (so DNS rebinding cannot swap an
   internal address in after the check, and IP-literal encodings are judged by the address they produce);
3. connects to one of the checked IP literals, never to the name again;
4. relays bytes with limits on connections, time, idle time and volume.

Redirects need no special case: the browser follows a redirect by asking the proxy for the new location, which is
judged like any other request. A refused request is answered `403` with an `X-TestPilot-Egress: denied; code=...`
header (a network failure is `502 ... error`), so a security denial is never mistaken for a broken site.

What this does not do: inspect or modify TLS traffic (it never sees inside a tunnel), authenticate its clients
(it listens on 127.0.0.1 on a random port, for one browser session), or prevent the browser process from opening
sockets that bypass the proxy. That last part is enforced by the browser flags in the adapter and, in deployment,
by the host firewall (docs/SECURE_BROWSER_NETWORKING.md).
"""

import asyncio
import contextlib
import ipaddress
import logging
import os
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app import audit
from app.security.netpolicy import EgressDenied, EgressPolicy, Resolver, resolve_safely

log = logging.getLogger(__name__)

HEAD_LIMIT = 64 * 1024
MAX_HEADERS = 100
_TOKEN = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_HOP_BY_HOP = {"connection", "proxy-connection", "proxy-authorization", "keep-alive", "upgrade", "host", "te", "trailer"}
MAX_RECORDED_DENIALS = 200
SNIFF_SECONDS = 2.0
_WS_HANDSHAKE = re.compile(rb"\r\nupgrade:\s*websocket", re.IGNORECASE)


@dataclass(frozen=True)
class Limits:
    max_connections: int = 64  # open at once
    connect_timeout: float = 10.0
    head_timeout: float = 15.0  # time a client has to send its request line and headers
    idle_timeout: float = 60.0  # no bytes either way
    max_conn_seconds: float = 600.0
    max_conn_bytes: int = 200 * 1024 * 1024  # up + down, per connection
    max_session_bytes: int = 1024 * 1024 * 1024  # up + down, whole browser session


@dataclass
class _Request:
    method: str
    target: str
    headers: list[tuple[str, str]]


@dataclass
class _Conn:
    bytes: int = 0
    cut: bool = False


@dataclass
class Stats:
    allowed: int = 0
    denied: int = 0
    errors: int = 0  # allowed by policy but could not connect: a network failure, not a security event
    bytes: int = 0
    denials: list[dict] = field(default_factory=list)


def _deny(code: str, detail: str) -> EgressDenied:
    return EgressDenied(code, detail)


def _parse_head(head: bytes) -> _Request:
    try:
        text = head[:-4].decode("latin-1")
    except UnicodeDecodeError as exc:  # latin-1 cannot fail; kept for clarity
        raise _deny("malformed", "undecodable request") from exc
    if "\x00" in text:
        raise _deny("malformed", "NUL byte in request")
    lines = text.split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) != 3 or not _TOKEN.match(parts[0]) or not parts[2].startswith("HTTP/1."):
        raise _deny("malformed", "bad request line")
    if len(lines) - 1 > MAX_HEADERS:
        raise _deny("malformed", "too many headers")
    headers = []
    for line in lines[1:]:
        name, sep, value = line.partition(":")
        if not sep or not _TOKEN.match(name):  # also rejects obs-fold continuation lines and bare LF injection
            raise _deny("malformed", "bad header line")
        if "\n" in value or "\r" in value:
            raise _deny("malformed", "bare line break in header")
        headers.append((name.lower(), value.strip()))
    return _Request(parts[0].upper(), parts[1], headers)


def _split_authority(target: str) -> tuple[str, int]:
    """host:port for CONNECT (the port is mandatory) with [v6] literals."""
    if target.startswith("["):
        host, _, rest = target[1:].partition("]")
        port_s = rest.removeprefix(":")
    else:
        host, _, port_s = target.rpartition(":")
    if not host or not port_s.isdigit() or not 0 < int(port_s) < 65536:
        raise _deny("malformed", "CONNECT needs host:port")
    return host, int(port_s)


def _destination(req: _Request) -> tuple[str, int, str]:
    """(host, port, path-and-query) of what the client wants. Raises EgressDenied for anything not plainly valid."""
    if req.method == "CONNECT":
        host, port = _split_authority(req.target)
        return host, port, ""
    if not req.target.lower().startswith(("http://", "https://", "ws://", "wss://")):
        scheme = req.target.split(":", 1)[0] if ":" in req.target[:12] else ""
        if scheme and scheme.isalpha():
            raise _deny("scheme", f"scheme '{scheme.lower()}' is not allowed")
        raise _deny("malformed", "not a proxy request (expected an absolute URL or CONNECT)")
    try:
        parts = urlsplit(req.target)
        port = parts.port
        host = parts.hostname
    except ValueError as exc:
        raise _deny("malformed", "unparseable URL") from exc
    if parts.scheme.lower() != "http":
        # https:// and wss:// arrive as CONNECT; an absolute https URI over the plain channel is a bypass attempt.
        raise _deny("scheme", f"scheme '{parts.scheme.lower()}' is not allowed on the plain HTTP channel")
    if parts.username is not None or parts.password is not None:
        raise _deny("malformed", "credentials in the URL are not allowed")
    if not host:
        raise _deny("malformed", "URL has no host")
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return host, port or 80, path


class EgressProxy:
    def __init__(
        self,
        policy: EgressPolicy,
        label: str = "",
        limits: Limits | None = None,
        resolver: Resolver | None = None,
    ):
        self.policy = policy
        self.label = label  # shown in every log line, e.g. "run-12"
        self.limits = limits or Limits()
        self.stats = Stats()
        self._resolver = resolver
        self._server: asyncio.Server | None = None
        self._tasks: set[asyncio.Task] = set()
        self._active = 0
        self.port = 0
        self.unix_path: str | None = None
        self.extra_self_ports: set[int] = set()  # ports of relays that lead back to this proxy (the sandbox's)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def start(self, unix_path: str | None = None) -> None:
        """Listen on 127.0.0.1:<random>, or, for a sandboxed browser, on a unix socket: the sandbox has no network at
        all, so a socket file is the only way to reach us and no TCP port is exposed on the host."""
        if unix_path:
            self._server = await asyncio.start_unix_server(self._client, unix_path, limit=HEAD_LIMIT)
            os.chmod(unix_path, 0o600)
        else:
            self._server = await asyncio.start_server(self._client, "127.0.0.1", 0, limit=HEAD_LIMIT)
            self.port = self._server.sockets[0].getsockname()[1]
        self.unix_path = unix_path
        audit.event("egress.proxy_started", scope=self.label, port=self.port, unix=bool(unix_path), allow_private=self.policy.allow_private)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        audit.event(
            "egress.proxy_stopped", scope=self.label, allowed=self.stats.allowed, denied=self.stats.denied,
            errors=self.stats.errors, bytes=self.stats.bytes,
        )

    # ---------- one client connection ----------

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task:
            self._tasks.add(task)
        try:
            await self._serve(reader, writer)
        except asyncio.CancelledError:
            raise
        except (ConnectionError, TimeoutError):  # the browser hung up mid-answer: ordinary, not an error
            log.debug("egress proxy: client went away (scope=%s)", self.label)
        except Exception:  # one connection must never take the proxy down; the browser sees a closed socket
            log.exception("egress proxy: unexpected error (scope=%s)", self.label)
        finally:
            with contextlib.suppress(Exception):
                writer.close()
            if task:
                self._tasks.discard(task)

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        lim = self.limits
        host, port, kind = "?", 0, "?"
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), lim.head_timeout)
        except asyncio.LimitOverrunError:
            return await self._refuse(writer, host, port, "?", _deny("malformed", "request head too large"))
        except (asyncio.IncompleteReadError, ConnectionError, TimeoutError):
            return
        try:
            req = _parse_head(head)
            host, port, path = _destination(req)
            kind = "connect" if req.method == "CONNECT" else "http"
            upgrade = self._upgrade(req) if kind == "http" else False
            if self._active >= lim.max_connections:
                raise _deny("limit", f"more than {lim.max_connections} simultaneous connections")
            if self.stats.bytes >= lim.max_session_bytes:
                raise _deny("budget", "this browser session used up its traffic budget")
            ips = await resolve_safely(host, port, self.policy, self._resolver)
            if port in ({self.port} | self.extra_self_ports) - {0} and any(ipaddress.ip_address(i).is_loopback for i in ips):
                raise _deny("proxy_self", "the proxy itself is not a destination")
        except EgressDenied as denied:
            return await self._refuse(writer, host, port, kind, denied)

        self._active += 1
        started = time.monotonic()
        conn = _Conn()
        ip = ""
        try:
            upstream = None
            for ip in ips:
                try:
                    upstream = await asyncio.wait_for(self._open(ip, port), lim.connect_timeout)
                    break
                except (OSError, TimeoutError):
                    continue
            if upstream is None:
                self.stats.errors += 1
                audit.event("egress.connect_failed", scope=self.label, host=host, port=port, kind=kind)
                return await self._reply(writer, 502, "Bad Gateway", "error", "connect_failed", "could not connect")
            up_reader, up_writer = upstream
            self.stats.allowed += 1
            try:
                if kind == "connect":
                    writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                    await writer.drain()
                    if not await self._first_bytes_ok(reader, up_writer, conn, host, port):
                        return
                else:
                    up_writer.write(self._forward_head(req, host, port, path, upgrade))
                await self._relay(reader, writer, up_reader, up_writer, conn)
            finally:
                with contextlib.suppress(Exception):
                    up_writer.close()
        finally:
            self._active -= 1
            audit.event(
                "egress.closed", scope=self.label, host=host, port=port, ip=ip, kind=kind, bytes=conn.bytes,
                seconds=round(time.monotonic() - started, 2),
            )

    async def _open(self, ip: str, port: int):
        """Connect to an address that was already checked. `ip` is a literal, so there is no second DNS lookup."""
        return await asyncio.open_connection(ip, port)

    async def _first_bytes_ok(self, reader, up_writer, conn: _Conn, host: str, port: int) -> bool:
        """Chrome sends ws:// through a CONNECT tunnel, so the Upgrade header is only visible as the first bytes
        inside it. Peek at them: a plaintext WebSocket handshake is refused unless ws:// is allowed; TLS (https,
        wss) and everything else is relayed untouched. The peeked bytes are forwarded first."""
        try:
            first = await asyncio.wait_for(reader.read(HEAD_LIMIT), SNIFF_SECONDS)
        except TimeoutError:
            return True  # the server speaks first; nothing to inspect
        if not first:
            return True
        if first[:4] == b"GET " and _WS_HANDSHAKE.search(first) and not self.policy.allow_websockets:
            self._record("websocket_disabled", host, port, "connect", "ws:// connections are disabled (EGRESS_ALLOW_WEBSOCKETS)")
            return False
        conn.bytes += len(first)
        self.stats.bytes += len(first)
        up_writer.write(first)
        await up_writer.drain()
        return True

    def _upgrade(self, req: _Request) -> bool:
        values = [v.lower() for n, v in req.headers if n == "upgrade"]
        if not values:
            return False
        if values != ["websocket"]:
            raise _deny("upgrade_unsupported", "only WebSocket upgrades are supported")  # e.g. h2c request smuggling
        if not self.policy.allow_websockets:
            raise _deny("websocket_disabled", "ws:// connections are disabled (EGRESS_ALLOW_WEBSOCKETS)")
        return True

    @staticmethod
    def _forward_head(req: _Request, host: str, port: int, path: str, upgrade: bool) -> bytes:
        authority = f"[{host}]" if ":" in host else host
        if port != 80:
            authority += f":{port}"
        out = [f"{req.method} {path} HTTP/1.1", f"Host: {authority}"]  # the URL decides the host, not a client-supplied header
        out += [f"{n}: {v}" for n, v in req.headers if n not in _HOP_BY_HOP]
        out += ["Connection: Upgrade", "Upgrade: websocket"] if upgrade else ["Connection: close"]
        return ("\r\n".join(out) + "\r\n\r\n").encode("latin-1")

    # ---------- relaying ----------

    async def _relay(self, c_reader, c_writer, u_reader, u_writer, conn: _Conn) -> None:
        lim = self.limits
        tasks = {
            asyncio.create_task(self._pipe(c_reader, u_writer, conn)),
            asyncio.create_task(self._pipe(u_reader, c_writer, conn)),
        }
        deadline = time.monotonic() + lim.max_conn_seconds
        try:
            while tasks and not conn.cut:
                done, tasks = await asyncio.wait(tasks, timeout=max(0.0, deadline - time.monotonic()), return_when=asyncio.FIRST_COMPLETED)
                if not done:  # lifetime reached
                    break
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _pipe(self, src: asyncio.StreamReader, dst: asyncio.StreamWriter, conn: _Conn) -> None:
        lim = self.limits
        try:
            while data := await asyncio.wait_for(src.read(65536), lim.idle_timeout):
                conn.bytes += len(data)
                self.stats.bytes += len(data)
                if conn.bytes > lim.max_conn_bytes or self.stats.bytes > lim.max_session_bytes:
                    conn.cut = True
                    self._record("budget", "?", 0, "relay", "traffic limit reached; connection closed")
                    return
                if dst.is_closing():  # the other side hung up while we were reading; uvloop raises on write, asyncio drops it
                    conn.cut = True
                    return
                dst.write(data)
                await dst.drain()
            if not dst.is_closing() and dst.can_write_eof():
                dst.write_eof()  # this direction is finished; the other may still be answering
        except (TimeoutError, ConnectionError, OSError):
            conn.cut = True

    # ---------- answers and records ----------

    def _record(self, code: str, host: str, port: int, kind: str, detail: str) -> None:
        self.stats.denied += 1
        entry = {"code": code, "host": host, "port": port, "kind": kind, "detail": detail}
        if len(self.stats.denials) < MAX_RECORDED_DENIALS:
            self.stats.denials.append(entry)
        audit.event("egress.denied", scope=self.label, **entry)

    async def _refuse(self, writer, host: str, port: int, kind: str, denied: EgressDenied) -> None:
        self._record(denied.code, host, port, kind, denied.detail)
        await self._reply(writer, 403, "Forbidden", "denied", denied.code, denied.detail)

    @staticmethod
    async def _reply(writer: asyncio.StreamWriter, status: int, reason: str, verdict: str, code: str, detail: str) -> None:
        body = f"TestPilot egress policy: {verdict} ({code}): {detail}\n".encode("latin-1", "replace")
        writer.write(
            f"HTTP/1.1 {status} {reason}\r\nX-TestPilot-Egress: {verdict}; code={code}\r\nContent-Type: text/plain\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body
        )
        with contextlib.suppress(ConnectionError, OSError):
            await writer.drain()
