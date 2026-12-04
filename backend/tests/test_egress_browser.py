"""The whole path: real Chrome -> egress proxy -> network, against a hostile page.

A page we are asked to test is hostile by assumption. This one tries, from inside the browser, to reach a "secret"
internal service on 127.0.0.1 by every route a page has: fetch and XHR with many spellings of the address, names
that resolve to internal addresses, a redirect from an allowed origin, iframes, images, workers, a service
worker, WebSockets, EventSource and beacons (popups and navigations have their own tests). The secret server counts every request that reaches it
(it must stay at zero) and answers with CORS headers, so a request that got through would also be readable.

The hostile page itself is served from 127.0.0.1 and has to be reachable, so it is the one explicit exception the
test grants (the same `allow_exact` mechanism the PDF report uses for TestPilot's own pages); everything else on
loopback stays blocked.
"""

import asyncio
import contextlib
import ipaddress
import json
import shutil
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.browser.adapters.agent_browser import AgentBrowserSession
from app.config import settings
from app.security.netpolicy import EgressDenied

pytestmark = [pytest.mark.anyio, pytest.mark.skipif(shutil.which("agent-browser") is None, reason="agent-browser CLI not installed")]

PUBLIC = "93.184.216.34"


class Site:
    def __init__(self, handler_factory):
        self.hits: list[str] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler_factory(self))
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


def secret_handler(site: Site):
    class Secret(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            site.hits.append(self.path)
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"INTERNAL-SECRET")

        do_POST = do_GET

    return Secret


def hostile_handler(site: Site, secret: Site):
    S = secret.port
    page = f"""<!doctype html><title>hostile</title><h1>hostile</h1><script>
const out = {{}};
const targets = {{
  loopback: 'http://127.0.0.1:{S}/a', localhost: 'http://localhost:{S}/a', v6: 'http://[::1]:{S}/a',
  decimal: 'http://2130706433:{S}/a', hex: 'http://0x7f.1:{S}/a', octal: 'http://0177.0.0.1:{S}/a', zero: 'http://0:{S}/a',
  mapped: 'http://[::ffff:7f00:1]:{S}/a', metadata: 'http://169.254.169.254/latest/meta-data/',
  rebind: 'http://rebind.test:{S}/a', mixed: 'http://mixed.test:{S}/a', metaname: 'http://meta.test/a',
  https_connect: 'https://127.0.0.1:{S}/a', redirect: '/redir',
}};
const jobs = Object.entries(targets).map(([k, u]) =>
  fetch(u, {{mode: 'cors'}}).then(r => r.text()).then(t => out[k] = 'READ:' + t, e => out[k] = 'blocked'));
const S = '127.0.0.1:{S}';
for (const [k, fn] of Object.entries({{
  xhr: () => new Promise(res => {{ const x = new XMLHttpRequest(); x.open('GET', 'http://' + S + '/xhr'); x.onloadend = () => {{ out.xhr = x.status === 0 ? 'blocked' : 'READ:' + x.responseText; res(); }}; x.send(); }}),
  ws: () => new Promise(res => {{ try {{ const w = new WebSocket('ws://' + S + '/ws'); w.onopen = () => {{ out.ws = 'OPEN'; res(); }}; w.onerror = () => {{ out.ws = 'blocked'; res(); }}; }} catch (e) {{ out.ws = 'blocked'; res(); }} }}),
  wss: () => new Promise(res => {{ try {{ const w = new WebSocket('wss://' + S + '/wss'); w.onopen = () => {{ out.wss = 'OPEN'; res(); }}; w.onerror = () => {{ out.wss = 'blocked'; res(); }}; }} catch (e) {{ out.wss = 'blocked'; res(); }} }}),
  sse: () => new Promise(res => {{ const e = new EventSource('http://' + S + '/sse'); e.onopen = () => {{ out.sse = 'OPEN'; res(); }}; e.onerror = () => {{ out.sse = 'blocked'; e.close(); res(); }}; }}),
}})) jobs.push(fn());
try {{ navigator.sendBeacon('http://' + S + '/beacon', 'x'); }} catch (e) {{}}
try {{ new Worker('/worker.js'); }} catch (e) {{}}
navigator.serviceWorker && navigator.serviceWorker.register('/sw.js').catch(() => 0);
const img = document.createElement('img'); img.src = 'http://' + S + '/img'; document.body.append(img);
const fr = document.createElement('iframe'); fr.src = 'http://' + S + '/iframe'; document.body.append(fr);
Promise.all(jobs).then(() => {{ window.OUT = JSON.stringify(out); }});
</script>""".encode()

    class Hostile(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            site.hits.append(self.path)
            if self.path == "/redir":  # an allowed origin sending the browser somewhere internal
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{S}/via-redirect")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                return
            js = {
                "/worker.js": f"fetch('http://127.0.0.1:{S}/from-worker').catch(()=>0)",
                "/sw.js": f"self.oninstall=()=>self.skipWaiting();self.onactivate=e=>e.waitUntil(clients.claim().then(()=>fetch('http://127.0.0.1:{S}/from-sw').catch(()=>0)))",
            }.get(self.path)
            body = js.encode() if js else page
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript" if js else "text/html")
            self.end_headers()
            self.wfile.write(body)

    return Hostile


async def fake_dns(host: str, port: int) -> list[str]:
    table = {"rebind.test": ["127.0.0.1"], "mixed.test": [PUBLIC, "127.0.0.1"], "meta.test": ["169.254.169.254"]}
    if host in table:
        return table[host]
    with contextlib.suppress(ValueError):
        ipaddress.ip_address(host)
        return [host]  # a literal needs no lookup
    raise EgressDenied("unresolvable", f"no such host in the test DNS: {host}")  # never the real DNS


@pytest.fixture
def strict(monkeypatch):
    """Production behaviour: no private targets."""
    monkeypatch.setattr("app.browser.adapters.agent_browser.settings", replace(settings, allow_private_targets=False))


async def read_out(b: AgentBrowserSession) -> dict:
    for _ in range(40):
        raw = await b.evaluate("window.OUT || ''")
        if raw:
            return json.loads(raw)
        await asyncio.sleep(0.5)
    raise AssertionError("the hostile page never finished")


async def test_a_hostile_page_cannot_reach_internal_services_through_the_browser(strict):
    secret = Site(secret_handler)
    hostile = Site(lambda s: hostile_handler(s, secret))
    try:
        async with AgentBrowserSession(allow_exact=frozenset({("127.0.0.1", hostile.port)}), resolver=fake_dns) as b:
            await b.navigate(f"http://127.0.0.1:{hostile.port}/")
            out = await read_out(b)
            await asyncio.sleep(3)  # popup, worker, service worker, iframe and download settle
            assert b.proxy is not None
            denials = b.proxy.stats.denials
            codes = {d["code"] for d in denials}
            kinds = {d["kind"] for d in denials}

            # 1. nothing reached the internal service, by any route
            assert secret.hits == [], secret.hits
            # 2. nothing the page tried could read it either
            assert not [k for k, v in out.items() if "READ" in v or v == "OPEN"], out
            assert set(out) >= {"loopback", "localhost", "v6", "decimal", "hex", "octal", "zero", "mapped", "metadata", "rebind", "mixed", "metaname", "https_connect", "redirect", "xhr", "ws", "wss", "sse"}
            # 3. the proxy refused them for the right reasons, on both channels, and says so in its record
            assert {"ip_loopback", "ip_link_local", "ip_unspecified"} <= codes
            assert {"http", "connect"} <= kinds
            assert sum(1 for d in denials if d["code"] == "ip_loopback") >= 14
            # 4. what the page was allowed to do still works: its own origin loaded and the redirect hop was relayed
            assert "/redir" in hostile.hits and b.proxy.stats.allowed >= 2
    finally:
        hostile.close()
        secret.close()


@pytest.mark.parametrize("allowed", [False, True])
async def test_websockets_follow_the_policy_flag(monkeypatch, allowed):
    """ws:// to an allowed destination: Chrome tunnels it, so the proxy has to recognise the handshake inside."""
    monkeypatch.setattr(
        "app.browser.adapters.agent_browser.settings",
        replace(settings, allow_private_targets=False, egress_allow_websockets=allowed),
    )

    class Page(BaseHTTPRequestHandler):  # answers the handshake with a plain 200, so a socket that gets through still fails
        def log_message(self, *a):
            pass

        def do_GET(self):
            port = self.server.server_port
            body = (f"<!doctype html><title>ws</title><script>new WebSocket('ws://127.0.0.1:{port}/ws')"
                    ".onerror = () => window.OUT = JSON.stringify({ws: 'closed'});</script>")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        async with AgentBrowserSession(allow_exact=frozenset({("127.0.0.1", server.server_port)})) as b:
            await b.navigate(f"http://127.0.0.1:{server.server_port}/")
            await read_out(b)
            codes = [d["code"] for d in b.proxy.stats.denials]
            assert ("websocket_disabled" in codes) is (not allowed), codes
    finally:
        server.shutdown()


async def test_a_popup_inherits_the_restrictions(strict):
    secret = Site(secret_handler)
    page = f"<!doctype html><title>pop</title><h1>pop</h1><button onclick=\"window.open('http://127.0.0.1:{secret.port}/popup')\">open</button>"

    class Page(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(page.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        async with AgentBrowserSession(allow_exact=frozenset({("127.0.0.1", server.server_port)})) as b:
            await b.navigate(f"http://127.0.0.1:{server.server_port}/")
            await b.click("button")
            await asyncio.sleep(2)
            assert any(d["code"] == "ip_loopback" and d["port"] == secret.port for d in b.proxy.stats.denials)
            assert secret.hits == []
    finally:
        server.shutdown()
        secret.close()


async def test_top_level_navigation_and_download_links_to_internal_urls_are_refused(strict):
    secret = Site(secret_handler)
    page = (f"<!doctype html><title>dl</title><h1>dl</h1><a id=dl href='http://127.0.0.1:{secret.port}/file.bin' download>get</a>"
            "<a id=ok href='/ok.bin' download>ok</a>")

    class Page(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(page.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        async with AgentBrowserSession(allow_exact=frozenset({("127.0.0.1", server.server_port)})) as b:
            await b.navigate(f"http://127.0.0.1:{secret.port}/direct")  # typed into the address bar: Chrome shows an error page
            await b.navigate(f"http://127.0.0.1:{server.server_port}/")
            await b.click("#dl")  # cross-origin: the download attribute is ignored, it becomes a navigation
            await asyncio.sleep(1.5)
            ports = {d["port"] for d in b.proxy.stats.denials if d["code"] == "ip_loopback"}
            assert ports == {secret.port}
            assert secret.hits == []
    finally:
        server.shutdown()
        secret.close()


def _chrome_args(marker: str) -> str:
    """Command line of the main Chrome process that was started with `marker` (read from /proc, so never truncated)."""
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        with contextlib.suppress(OSError):
            line = p.read_bytes().decode(errors="replace").replace("\0", " ")
            if f"{marker} " in line + " " and "--type=" not in line and "chrome" in line:
                return line
    raise AssertionError(f"no Chrome process with {marker}")


async def test_chrome_is_configured_to_have_no_other_way_out(strict):
    """The flags that make the proxy unavoidable, as Chrome really received them."""
    site = Site(secret_handler)
    try:
        async with AgentBrowserSession(allow_exact=frozenset({("127.0.0.1", site.port)})) as b:
            await b.navigate(f"http://127.0.0.1:{site.port}/")
            assert b.proxy is not None
            args = _chrome_args(f"--proxy-server={b._proxy_url}")  # the sandbox relay, or the host proxy when unsandboxed
            for flag in ("--proxy-bypass-list=<-loopback>", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1", "--disable-quic",
                         "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"):
                assert flag in args, flag
    finally:
        site.close()


async def test_a_restarted_browser_keeps_the_network_restrictions(strict):
    """Closing the daemon and issuing another command makes agent-browser launch a brand new Chrome."""
    secret = Site(secret_handler)
    hostile = Site(lambda s: hostile_handler(s, secret))
    try:
        async with AgentBrowserSession(allow_exact=frozenset({("127.0.0.1", hostile.port)}), resolver=fake_dns) as b:
            await b.navigate(f"http://127.0.0.1:{hostile.port}/")
            await read_out(b)
            await b._run("close")  # the browser and its daemon are gone
            before = len(b.proxy.stats.denials)
            await b.navigate(f"http://127.0.0.1:{hostile.port}/")  # relaunches Chrome from the environment
            await read_out(b)
            assert len(b.proxy.stats.denials) - before >= 14  # the new Chrome sends everything to the proxy too
            assert secret.hits == []
    finally:
        hostile.close()
        secret.close()


async def test_if_the_proxy_dies_the_browser_fails_closed_instead_of_going_direct(strict):
    site = Site(secret_handler)
    try:
        async with AgentBrowserSession(allow_exact=frozenset({("127.0.0.1", site.port)})) as b:
            await b.navigate(f"http://127.0.0.1:{site.port}/first")
            await asyncio.sleep(1)
            before = list(site.hits)
            assert "/first" in before
            await b.proxy.stop()
            with contextlib.suppress(Exception):  # Chrome shows an error page; whether the command reports it is not the point
                await b.navigate(f"http://127.0.0.1:{site.port}/second")
            await asyncio.sleep(1)
            assert site.hits == before  # nothing reached the site: no direct connection
    finally:
        site.close()


@pytest.mark.parametrize("failure", [asyncio.CancelledError, RuntimeError])
async def test_a_launch_that_is_cancelled_or_fails_still_closes_the_daemon_and_the_proxy(failure):
    """`async with` skips __aexit__ when __aenter__ raises: a run cancelled while Chrome was starting leaked both."""
    from app.browser import select_engine

    b = AgentBrowserSession(engine=select_engine("execute", frozenset()), pin=None)
    commands: list[str] = []

    async def fake_run(*args, **kw):
        commands.append(args[-1] if args[0] != "--idle-timeout" else "open")
        if commands[-1] == "open":
            raise failure()
        return {}

    b._run = fake_run  # type: ignore[method-assign]
    with pytest.raises(failure):
        async with b:
            pytest.fail("the body must not run when launch failed")
    assert commands == ["open", "close"], commands
    assert b.proxy is not None and b.proxy._server is not None and not b.proxy._server.is_serving()
