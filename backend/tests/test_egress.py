"""SSRF regression tests: the destination policy and the filtering proxy.

Nothing here contacts a real internal system or cloud metadata service. Hostile destinations are either refused
before any connection is attempted, or are local servers on 127.0.0.1 whose request counters must stay at zero.
DNS is faked wherever a test needs a name to resolve to something specific.
"""

import asyncio
import contextlib
import ipaddress
import json
import logging

import pytest

from app.security.egress_proxy import EgressProxy, Limits
from app.security.netpolicy import (
    EgressDenied,
    EgressPolicy,
    ip_block_reason,
    resolve_safely,
    system_resolver,
)

pytestmark = pytest.mark.anyio

PUBLIC = "93.184.216.34"  # a public address; the tests never connect to it


# ---------- the address policy ----------

BLOCKED = [
    "127.0.0.1", "127.1.2.3", "::1", "0.0.0.0", "0.1.2.3", "::",
    "169.254.169.254", "169.254.0.1", "fe80::1", "fd00:ec2::254", "100.100.100.200", "192.0.0.192",
    "10.0.0.1", "10.255.255.255", "172.16.0.1", "172.31.255.255", "192.168.1.1", "fc00::1", "fd12:3456::1",
    "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "::ffff:7f00:1",
    "64:ff9b::7f00:1", "64:ff9b::a9fe:a9fe", "64:ff9b::a00:1",  # NAT64 embedding loopback / metadata / 10.0.0.1
    "2002:7f00:1::", "2001:0:4136:e378:8000:63bf:3fff:fdd2",  # 6to4 and Teredo
    "224.0.0.1", "ff02::1", "255.255.255.255", "240.0.0.1", "198.18.0.1", "100.64.0.1", "192.0.0.1",
]
PUBLIC_OK = [PUBLIC, "8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808"]


@pytest.mark.parametrize("raw", BLOCKED)
def test_internal_addresses_are_refused(raw):
    assert ip_block_reason(ipaddress.ip_address(raw)) is not None


@pytest.mark.parametrize("raw", PUBLIC_OK)
def test_public_addresses_are_allowed(raw):
    assert ip_block_reason(ipaddress.ip_address(raw)) is None


@pytest.mark.parametrize("raw", ["127.0.0.1", "::1", "10.1.2.3", "192.168.0.5", "fc00::1", "::ffff:127.0.0.1"])
def test_private_mode_allows_local_networks_only(raw):
    assert ip_block_reason(ipaddress.ip_address(raw), allow_private=True) is None


@pytest.mark.parametrize(
    "raw", ["169.254.169.254", "fe80::1", "fd00:ec2::254", "100.100.100.200", "192.0.0.192", "0.0.0.0", "::ffff:169.254.169.254", "64:ff9b::a9fe:a9fe"]
)
def test_private_mode_never_unblocks_metadata_and_link_local(raw):
    assert ip_block_reason(ipaddress.ip_address(raw), allow_private=True) is not None


def fake_dns(table: dict[str, list[str]], calls: list | None = None):
    async def resolve(host: str, port: int) -> list[str]:
        if calls is not None:
            calls.append(host)
        if host not in table:
            raise EgressDenied("unresolvable", f"could not resolve '{host}'")
        return table[host]

    return resolve


async def verdict(host, port=80, table=None):
    try:
        await resolve_safely(host, port, EgressPolicy(), fake_dns(table or {}))
    except EgressDenied as e:
        return e.code
    return "allowed"


async def test_dns_answers_are_judged_by_address():
    t = {
        "public.test": [PUBLIC],
        "internal.test": ["10.0.0.7"],
        "loop.test": ["127.0.0.1"],
        "meta.test": ["169.254.169.254"],
        "v6loop.test": ["::1"],
        "mapped.test": ["::ffff:127.0.0.1"],
        "mixed.test": [PUBLIC, "127.0.0.1"],  # one bad answer poisons the name
        "mixed2.test": ["127.0.0.1", PUBLIC],
        "empty.test": [],
    }
    assert await verdict("public.test", table=t) == "allowed"
    for name in ("internal.test", "loop.test", "meta.test", "v6loop.test", "mapped.test", "mixed.test", "mixed2.test"):
        assert (await verdict(name, table=t)).startswith("ip_"), name
    assert await verdict("empty.test", table=t) == "unresolvable"
    assert await verdict("nowhere.test", table=t) == "unresolvable"


async def test_names_and_malformed_hosts_are_refused_without_resolving():
    calls: list = []
    for host in ("metadata.google.internal", "foo.internal", "bad host", "a/b", "user@host", "", "x" * 300, "a\x00b", "a%2fb"):
        with pytest.raises(EgressDenied):
            await resolve_safely(host, 80, EgressPolicy(), fake_dns({}, calls))
    assert calls == []  # refused on syntax, DNS never consulted
    with pytest.raises(EgressDenied):
        await resolve_safely("public.test", 0, EgressPolicy(), fake_dns({"public.test": [PUBLIC]}))
    with pytest.raises(EgressDenied):
        await resolve_safely("public.test", 70000, EgressPolicy(), fake_dns({"public.test": [PUBLIC]}))


@pytest.mark.parametrize(
    "host",
    ["localhost", "127.0.0.1", "127.1", "2130706433", "0x7f000001", "0x7f.0.0.1", "0177.0.0.1", "017700000001", "0", "0.0.0.0",
     "[::1]", "::1", "::ffff:127.0.0.1", "[::ffff:7f00:1]", "169.254.169.254", "2852039166", "0xa9fea9fe", "0251.0376.0251.0376"],
)
async def test_every_encoding_of_an_internal_address_is_refused_by_the_real_resolver(host):
    """The system resolver turns decimal/octal/hex/short forms into the address a connection would really use."""
    with pytest.raises(EgressDenied) as e:
        await resolve_safely(host, 80, EgressPolicy(), system_resolver)
    assert e.value.code.startswith(("ip_", "unresolvable", "malformed")), e.value.code


# ---------- the proxy, driven with raw sockets ----------


class Origin:
    """A local server that records what reached it."""

    def __init__(self, response: bytes = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok", big: int = 0):
        self.requests: list[bytes] = []
        self.connections = 0
        self.response = response
        self.big = big
        self.port = 0

    async def _handle(self, reader, writer):
        self.connections += 1
        try:
            data = await asyncio.wait_for(reader.read(65536), 2)
        except TimeoutError:
            data = b""
        self.requests.append(data)
        if data[:4] == b"echo":  # echo mode for CONNECT tests
            writer.write(data)
            await writer.drain()
        elif self.big:
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
            with contextlib.suppress(ConnectionError, OSError):
                for _ in range(self.big // 16384):
                    writer.write(b"x" * 16384)
                    await writer.drain()
        else:
            writer.write(self.response)
            await writer.drain()
        writer.close()

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()


@contextlib.asynccontextmanager
async def proxy_for(*origins: Origin, resolver=None, **kw):
    allow = frozenset(("127.0.0.1", o.port) for o in origins)
    limits = kw.pop("limits", None)
    policy = EgressPolicy(allow_exact=allow, **kw)
    p = EgressProxy(policy, label="test", resolver=resolver, limits=limits)
    await p.start()
    try:
        yield p
    finally:
        await p.stop()


async def talk(proxy: EgressProxy, payload: bytes, wait: float = 3.0) -> bytes:
    r, w = await asyncio.open_connection("127.0.0.1", proxy.port)
    w.write(payload)
    await w.drain()
    out = b""
    with contextlib.suppress(TimeoutError, ConnectionError):
        while chunk := await asyncio.wait_for(r.read(65536), wait):
            out += chunk
    w.close()
    return out


def status(resp: bytes) -> int:
    return int(resp.split(b" ", 2)[1]) if resp.startswith(b"HTTP/") else 0


def get(url: str, extra: str = "") -> bytes:
    return f"GET {url} HTTP/1.1\r\nHost: whatever.example\r\n{extra}\r\n".encode()


async def test_allowed_plain_http_is_relayed_and_rewritten():
    async with Origin() as site, proxy_for(site) as p:
        resp = await talk(p, get(f"http://127.0.0.1:{site.port}/page?x=1", "Proxy-Authorization: Basic c2VjcmV0\r\nProxy-Connection: keep-alive\r\nAccept: text/html\r\n"))
    assert status(resp) == 200 and resp.endswith(b"ok")
    sent = site.requests[0].decode().lower()
    assert sent.startswith("get /page?x=1 http/1.1")
    assert f"host: 127.0.0.1:{site.port}" in sent and "whatever.example" not in sent  # the URL decides the host
    assert "proxy-authorization" not in sent and "proxy-connection" not in sent and "secret" not in sent
    assert "connection: close" in sent and "accept: text/html" in sent
    assert p.stats.allowed == 1 and p.stats.denied == 0


async def test_connect_tunnel_to_an_allowed_destination_relays_bytes_both_ways():
    async with Origin() as site, proxy_for(site) as p:
        r, w = await asyncio.open_connection("127.0.0.1", p.port)
        w.write(f"CONNECT 127.0.0.1:{site.port} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        assert (await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 3)).startswith(b"HTTP/1.1 200")
        w.write(b"echo hello")
        assert await asyncio.wait_for(r.read(100), 3) == b"echo hello"
        w.close()


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ("CONNECT 127.0.0.1:{port} HTTP/1.1\r\n\r\n", "ip_loopback"),
        ("CONNECT [::1]:{port} HTTP/1.1\r\n\r\n", "ip_loopback"),
        ("CONNECT 169.254.169.254:80 HTTP/1.1\r\n\r\n", "ip_link_local"),
        ("CONNECT 0.0.0.0:{port} HTTP/1.1\r\n\r\n", "ip_unspecified"),
        ("CONNECT 10.0.0.5:443 HTTP/1.1\r\n\r\n", "ip_private"),
        ("CONNECT [fd00:ec2::254]:80 HTTP/1.1\r\n\r\n", "ip_metadata"),
        ("CONNECT [::ffff:127.0.0.1]:{port} HTTP/1.1\r\n\r\n", "ip_loopback"),
        ("CONNECT 2130706433:{port} HTTP/1.1\r\n\r\n", "ip_loopback"),
        ("CONNECT 0x7f.1:{port} HTTP/1.1\r\n\r\n", "ip_loopback"),
        ("CONNECT localhost:{port} HTTP/1.1\r\n\r\n", "ip_loopback"),
        ("CONNECT metadata.google.internal:80 HTTP/1.1\r\n\r\n", "host_blocked"),
        ("GET http://127.0.0.1:{port}/secret HTTP/1.1\r\nHost: x\r\n\r\n", "ip_loopback"),
        ("GET http://169.254.169.254/latest/meta-data/ HTTP/1.1\r\nHost: x\r\n\r\n", "ip_link_local"),
        ("GET http://[::1]:{port}/ HTTP/1.1\r\nHost: x\r\n\r\n", "ip_loopback"),
        ("GET http://0177.0.0.1:{port}/ HTTP/1.1\r\nHost: x\r\n\r\n", "ip_loopback"),
        ("GET http://user:pw@127.0.0.1:{port}/ HTTP/1.1\r\nHost: x\r\n\r\n", "malformed"),
        ("GET ftp://example.com/ HTTP/1.1\r\n\r\n", "scheme"),
        ("GET file:///etc/passwd HTTP/1.1\r\n\r\n", "scheme"),
        ("GET gopher://example.com/ HTTP/1.1\r\n\r\n", "scheme"),
        ("GET https://example.com/ HTTP/1.1\r\n\r\n", "scheme"),  # https must arrive as CONNECT
        ("GET /secret HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n", "malformed"),  # origin-form: someone using it as a server
        ("CONNECT example.com HTTP/1.1\r\n\r\n", "malformed"),  # no port
        ("CONNECT example.com:0 HTTP/1.1\r\n\r\n", "malformed"),
        ("CONNECT example.com:70000 HTTP/1.1\r\n\r\n", "malformed"),
        ("CONNECT example.com:abc HTTP/1.1\r\n\r\n", "malformed"),
        ("GET http://a b/ HTTP/1.1\r\n\r\n", "malformed"),
        ("GARBAGE\r\n\r\n", "malformed"),
        ("GET http://example.com/ HTTP/1.1\r\nBad Header\r\n\r\n", "malformed"),
        ("GET http://example.com/ HTTP/1.1\r\n folded: x\r\n\r\n", "malformed"),
        ("GET http://example.com/\x00 HTTP/1.1\r\n\r\n", "malformed"),
        ("GET http://example.com/ HTTP/1.1\r\nX: a\nInjected: b\r\n\r\n", "malformed"),
        ("GET http://example.com/ HTTP/1.1\r\nUpgrade: h2c\r\nConnection: Upgrade, HTTP2-Settings\r\n\r\n", "upgrade_unsupported"),
        ("GET http://example.com/ HTTP/1.1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n", "websocket_disabled"),
    ],
)
async def test_hostile_requests_are_refused_and_never_reach_the_network(payload, code):
    async with Origin() as secret, proxy_for() as p:
        resp = await talk(p, payload.format(port=secret.port).encode())
        assert status(resp) == 403, resp
        assert f"code={code}".encode() in resp.split(b"\r\n\r\n")[0].lower() or code.encode() in resp
        assert b"x-testpilot-egress: denied" in resp.lower()  # a policy denial, not a network failure
        assert secret.connections == 0
        assert p.stats.denied == 1 and p.stats.allowed == 0
        assert p.stats.denials[0]["code"] == code


async def test_oversized_request_head_is_refused():
    async with proxy_for() as p:
        resp = await talk(p, b"GET http://example.com/ HTTP/1.1\r\nX: " + b"a" * 70000 + b"\r\n\r\n")
        assert status(resp) == 403
        assert p.stats.denials[0]["code"] == "malformed"


async def test_a_name_that_resolves_to_an_internal_address_is_refused():
    async with Origin() as secret, proxy_for(resolver=fake_dns({"evil.test": ["127.0.0.1"], "mixed.test": [PUBLIC, "127.0.0.1"], "meta.test": ["169.254.169.254"]})) as p:
        for name in ("evil.test", "mixed.test", "meta.test"):
            assert status(await talk(p, f"CONNECT {name}:{secret.port} HTTP/1.1\r\n\r\n".encode())) == 403
            assert status(await talk(p, get(f"http://{name}:{secret.port}/"))) == 403
        assert secret.connections == 0 and p.stats.denied == 6


async def test_the_connection_goes_to_the_address_that_was_checked_not_to_a_second_lookup():
    """DNS rebinding: the name is resolved once. Even if the next lookup would return 127.0.0.1, it is never made."""
    calls: list = []
    answers = iter([[PUBLIC], ["127.0.0.1"], ["127.0.0.1"]])

    async def rebinding(host, port):
        calls.append(host)
        return next(answers)

    async with Origin() as site, proxy_for(resolver=rebinding) as p:
        opened: list = []

        async def spy(ip, port):
            opened.append((ip, port))
            return await asyncio.open_connection("127.0.0.1", site.port)  # stand-in for the public server

        p._open = spy  # type: ignore[method-assign]
        resp = await talk(p, get("http://rebind.test/"))
        assert status(resp) == 200
        assert opened == [(PUBLIC, 80)]  # an IP literal: no name was handed to the connector
        assert calls == ["rebind.test"]  # exactly one lookup for the whole request
        # The next request for the same name now resolves to loopback: refused at the new request.
        assert status(await talk(p, get("http://rebind.test/"))) == 403


async def test_a_redirect_is_just_another_request_and_is_judged_again():
    redirect = b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:1/secret\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    async with Origin(redirect) as public, Origin() as secret, proxy_for(public) as p:
        first = await talk(p, get(f"http://127.0.0.1:{public.port}/start"))
        assert status(first) == 302  # the public hop is allowed and relayed untouched
        # what the browser does next, following the Location header:
        second = await talk(p, get(f"http://127.0.0.1:{secret.port}/secret"))
        assert status(second) == 403 and secret.connections == 0


async def test_websocket_upgrade_is_refused_unless_enabled_then_forwarded():
    handshake = "GET http://ws.test/chat HTTP/1.1\r\nHost: ws.test\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: abc\r\n\r\n"
    async with Origin() as site:
        dns = fake_dns({"ws.test": [PUBLIC]})
        async with proxy_for(resolver=dns) as off:
            assert status(await talk(off, handshake.encode())) == 403
            assert off.stats.denials[0]["code"] == "websocket_disabled"
        async with proxy_for(resolver=dns, allow_websockets=True) as on:

            async def spy(ip, port):
                assert ip == PUBLIC
                return await asyncio.open_connection("127.0.0.1", site.port)

            on._open = spy  # type: ignore[method-assign]
            assert status(await talk(on, handshake.encode())) == 200
            sent = site.requests[0].decode().lower()
            assert "upgrade: websocket" in sent and "connection: upgrade" in sent and "sec-websocket-key: abc" in sent


async def test_a_plaintext_websocket_handshake_inside_a_connect_tunnel_is_refused_unless_enabled():
    """Chrome sends ws:// through CONNECT, so the handshake is only visible inside the tunnel."""
    hs = b"GET /chat HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n"
    async with Origin() as site:
        async with proxy_for(site) as p:
            r, w = await asyncio.open_connection("127.0.0.1", p.port)
            w.write(f"CONNECT 127.0.0.1:{site.port} HTTP/1.1\r\n\r\n".encode() + hs)
            data = await asyncio.wait_for(r.read(65536), 3)
            assert data.startswith(b"HTTP/1.1 200") and await asyncio.wait_for(r.read(10), 3) == b""  # then closed
            assert [d["code"] for d in p.stats.denials] == ["websocket_disabled"]
            assert all(b"upgrade" not in q.lower() for q in site.requests)  # never reached the server
        async with proxy_for(site, allow_websockets=True) as p:
            r, w = await asyncio.open_connection("127.0.0.1", p.port)
            w.write(f"CONNECT 127.0.0.1:{site.port} HTTP/1.1\r\n\r\n".encode() + hs)
            await asyncio.wait_for(r.read(65536), 3)
            await asyncio.sleep(0.2)
            assert any(b"upgrade: websocket" in q.lower() for q in site.requests)
        w.close()


async def test_a_tls_looking_tunnel_is_relayed_untouched():
    async with Origin() as site, proxy_for(site) as p:
        r, w = await asyncio.open_connection("127.0.0.1", p.port)
        w.write(f"CONNECT 127.0.0.1:{site.port} HTTP/1.1\r\n\r\n".encode() + b"\x16\x03\x01\x00\x05hello")
        await asyncio.wait_for(r.read(65536), 3)
        await asyncio.sleep(0.2)
        assert site.requests and site.requests[0].startswith(b"\x16\x03\x01")
        w.close()


async def test_connection_limit():
    async with Origin() as site, proxy_for(site, limits=Limits(max_connections=1, idle_timeout=5)) as p:
        r1, w1 = await asyncio.open_connection("127.0.0.1", p.port)
        w1.write(f"CONNECT 127.0.0.1:{site.port} HTTP/1.1\r\n\r\n".encode())
        await r1.readuntil(b"\r\n\r\n")  # first tunnel stays open
        resp = await talk(p, f"CONNECT 127.0.0.1:{site.port} HTTP/1.1\r\n\r\n".encode())
        assert status(resp) == 403 and p.stats.denials[-1]["code"] == "limit"
        w1.close()


async def test_a_response_larger_than_the_connection_budget_is_cut():
    async with Origin(big=2_000_000) as site, proxy_for(site, limits=Limits(max_conn_bytes=100_000)) as p:
        resp = await talk(p, get(f"http://127.0.0.1:{site.port}/"))
        assert 0 < len(resp) < 400_000
        assert any(d["code"] == "budget" for d in p.stats.denials)


async def test_the_session_traffic_budget_stops_new_connections():
    async with Origin(big=400_000) as site, proxy_for(site, limits=Limits(max_session_bytes=50_000)) as p:
        await talk(p, get(f"http://127.0.0.1:{site.port}/"))
        resp = await talk(p, get(f"http://127.0.0.1:{site.port}/"))
        assert status(resp) == 403 and p.stats.denials[-1]["code"] == "budget"


async def test_idle_tunnels_are_closed():
    class Silent(Origin):
        async def _handle(self, reader, writer):
            await asyncio.sleep(10)

    async with Silent() as site, proxy_for(site, limits=Limits(idle_timeout=0.3)) as p:
        r, w = await asyncio.open_connection("127.0.0.1", p.port)
        w.write(f"CONNECT 127.0.0.1:{site.port} HTTP/1.1\r\n\r\n".encode() + b"zzz")  # not a handshake: no sniff delay
        await r.readuntil(b"\r\n\r\n")
        assert await asyncio.wait_for(r.read(10), 3) == b""  # closed by the proxy, not by us
        w.close()


async def test_the_proxy_is_not_a_destination_for_itself():
    async with proxy_for(allow_private=True) as p:
        resp = await talk(p, f"CONNECT 127.0.0.1:{p.port} HTTP/1.1\r\n\r\n".encode())
        assert status(resp) == 403 and p.stats.denials[0]["code"] == "proxy_self"


async def test_private_mode_lets_local_sites_through_but_not_metadata():
    async with Origin() as site, proxy_for(allow_private=True) as p:
        assert status(await talk(p, get(f"http://127.0.0.1:{site.port}/"))) == 200
        assert status(await talk(p, get("http://169.254.169.254/"))) == 403


async def test_a_network_failure_is_reported_differently_from_a_denial():
    async with Origin() as gone:
        port = gone.port
    async with proxy_for() as p:
        p.policy = EgressPolicy(allow_exact=frozenset({("127.0.0.1", port)}))
        resp = await talk(p, get(f"http://127.0.0.1:{port}/"))
        assert status(resp) == 502 and b"x-testpilot-egress: error" in resp.lower()
        assert p.stats.errors == 1 and p.stats.denied == 0


async def test_stopping_the_proxy_closes_open_tunnels():
    async with Origin() as site, proxy_for(site) as p:
        r, w = await asyncio.open_connection("127.0.0.1", p.port)
        w.write(f"CONNECT 127.0.0.1:{site.port} HTTP/1.1\r\n\r\n".encode())
        await r.readuntil(b"\r\n\r\n")
    assert await asyncio.wait_for(r.read(10), 3) == b""
    w.close()


async def test_concurrent_requests_are_all_judged_independently():
    async with Origin() as site, Origin() as secret, proxy_for(site) as p:
        jobs = [talk(p, get(f"http://127.0.0.1:{(site if i % 2 == 0 else secret).port}/{i}")) for i in range(40)]
        results = await asyncio.gather(*jobs)
        assert [status(r) for r in results] == [200 if i % 2 == 0 else 403 for i in range(40)]
        assert secret.connections == 0 and site.connections == 20


async def test_audit_log_distinguishes_denials_and_never_contains_secrets(caplog):
    caplog.set_level(logging.INFO, logger="testpilot.audit")
    async with Origin() as site, proxy_for(site) as p:
        await talk(p, get(f"http://127.0.0.1:{site.port}/ok?api_key=SUPERSECRET123", "Authorization: Bearer SUPERSECRET123\r\nCookie: s=SUPERSECRET123\r\n"))
        await talk(p, get("http://169.254.169.254/latest?token=SUPERSECRET123"))
        await talk(p, b"CONNECT 127.0.0.1:1 HTTP/1.1\r\n\r\n")
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "testpilot.audit"]
    names = [e["event"] for e in events]
    assert {"egress.proxy_started", "egress.denied", "egress.closed", "egress.proxy_stopped"} <= set(names)
    denied = [e for e in events if e["event"] == "egress.denied"]
    assert {d["code"] for d in denied} == {"ip_link_local", "ip_loopback"} and all(d["scope"] == "test" for d in denied)
    assert "SUPERSECRET123" not in " ".join(r.getMessage() for r in caplog.records)


async def test_relaying_into_a_peer_that_has_hung_up_ends_quietly():
    """uvloop raises RuntimeError when written to after close, which escaped the relay task (seen once in a full run)."""
    from app.security.egress_proxy import _Conn

    server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    _, dead = await asyncio.open_connection("127.0.0.1", port)
    dead.close()
    await dead.wait_closed()
    src = asyncio.StreamReader()
    src.feed_data(b"data that arrives after the peer left")
    src.feed_eof()
    conn = _Conn()
    async with proxy_for() as p:
        await p._pipe(src, dead, conn)  # must return, not raise
    assert conn.cut
    server.close()
    await server.wait_closed()
