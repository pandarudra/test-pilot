"""The OS-level boundary (layer 4), tested at runtime: what a process INSIDE the sandbox can and cannot do.

These do not test the egress policy (test_egress*.py does). They assume the browser is fully compromised or its proxy
flags are stripped, and check that the namespaces, the mount root, the dropped capabilities and the cgroup limits
still hold. Nothing here contacts a real network service: the "forbidden" listeners are started by the tests.
"""

import asyncio
import contextlib
import json
import os
import shutil
import socket
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from app.browser.base import BrowserError
from app.config import settings
from app.security import sandbox as sbx
from app.security.sandbox import Sandbox, SandboxUnavailable

pytestmark = [pytest.mark.anyio, pytest.mark.skipif(not sbx.has_run_in_sandbox_support(), reason="needs Linux user namespaces and agent-browser")]

PY = "/usr/bin/python3"


@contextlib.asynccontextmanager
async def sandboxed(**settings_override):
    old = sbx.settings
    sbx.settings = replace(settings, **settings_override) if settings_override else settings
    sb = Sandbox("test", allow_raw=True)
    try:
        await sb.start()
        yield sb
    finally:
        await sb.stop()
        sbx.settings = old


async def py(sb: Sandbox, code: str, timeout: float = 30) -> tuple[int, str, str]:
    rc, out, err = await sb.run([PY, "-c", code], timeout=timeout)
    return rc, out.decode().strip(), err.decode().strip()


class Listener:
    """A TCP service on the host that must stay unreachable. Counts connection attempts."""

    def __init__(self, host: str = "0.0.0.0"):
        self.sock = socket.socket()
        self.sock.bind((host, 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        self.hits = 0
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            self.hits += 1
            c.close()

    def close(self):
        self.sock.close()


def lan_ip() -> str:
    with contextlib.closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as s:
        s.connect(("10.255.255.255", 1))  # no packet is sent: this only asks the kernel which address it would use
        return s.getsockname()[0]


async def test_the_host_can_sandbox_and_says_why_when_it_cannot():
    st = await sbx.status(refresh=True)
    assert st.available, st.reason


async def test_the_sandbox_has_only_loopback_and_a_dead_end_interface_and_nothing_is_reachable():
    victim = Listener()
    try:
        async with sandboxed() as sb:
            _, out, _ = await py(sb, "print(open('/proc/net/dev').read())")
            names = [line.split(":")[0].strip() for line in out.splitlines()[2:]]
            assert names == ["lo", "tp0"], out
            _, routes, _ = await py(sb, "print(open('/proc/net/route').read())")
            assert len(routes.splitlines()) == 1, routes  # the header only: no IPv4 route anywhere
            probe = f"""
import socket, json
res = {{}}
def tcp(af, addr, port):
    s = socket.socket(af); s.settimeout(3)
    try: s.connect((addr, port)); return 'CONNECTED'
    except OSError as e: return e.__class__.__name__ + ':' + str(e.errno)
res['public_v4'] = tcp(socket.AF_INET, '1.1.1.1', 80)
res['dummy_neighbour'] = tcp(socket.AF_INET, '192.0.2.2', 80)
res['link_local_v6'] = tcp(socket.AF_INET6, 'fe80::1%tp0', 80)
res['private_v4'] = tcp(socket.AF_INET, '10.0.0.1', 80)
res['metadata'] = tcp(socket.AF_INET, '169.254.169.254', 80)
res['public_v6'] = tcp(socket.AF_INET6, '2606:4700:4700::1111', 80)
res['host_loopback'] = tcp(socket.AF_INET, '127.0.0.1', {victim.port})
res['host_loopback_v6'] = tcp(socket.AF_INET6, '::1', {victim.port})
res['host_lan'] = tcp(socket.AF_INET, '{lan_ip()}', {victim.port})
u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try: u.sendto(b'x', ('8.8.8.8', 53)); res['udp'] = 'SENT'
except OSError as e: res['udp'] = e.__class__.__name__ + ':' + str(e.errno)
try: res['dns'] = socket.gethostbyname('example.com')
except OSError as e: res['dns'] = 'failed'
print(json.dumps(res))
"""
            _, out, _ = await py(sb, probe)
            res = json.loads(out)
            assert all(v != "CONNECTED" and v != "SENT" for v in res.values()), res
            assert res["dns"] == "failed", res
            await asyncio.sleep(0.3)
            assert victim.hits == 0, "a connection from the sandbox reached the host service"
    finally:
        victim.close()


async def test_real_chrome_without_any_proxy_flags_cannot_reach_the_host_or_the_lan():
    """A compromised renderer, or a stripped flag, is the case the proxy cannot help with: the namespace must."""
    chrome = settings.browser_executable or shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        pytest.skip("no Chrome")
    victim = Listener()
    targets = [f"http://127.0.0.1:{victim.port}/", f"http://{lan_ip()}:{victim.port}/", "http://169.254.169.254/", "http://1.1.1.1/"]
    script = f"""
import http.server, json, subprocess, threading
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header('Content-Type', 'text/html'); self.end_headers(); self.wfile.write(b'<h1 id=x>INSIDE-OK</h1>')
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 8123), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
def dump(url):
    r = subprocess.run([{chrome!r}, '--headless=new', '--disable-gpu', '--no-proxy-server', '--user-data-dir=/tmp/cprof', '--virtual-time-budget=5000', '--dump-dom', url],
                       capture_output=True, text=True, timeout=60)
    return r.stdout, r.stderr
res = {{'control': 'INSIDE-OK' in dump('http://127.0.0.1:8123/')[0]}}
for t in {targets!r}:
    out, err = dump(t)
    res[t] = 'INSIDE-OK' in out or 'Page load failed: net::ERR_' not in err  # True means it somehow loaded
print(json.dumps(res))
"""
    try:
        async with sandboxed() as sb:
            _, out, err = await py(sb, script, timeout=240)
            res = json.loads(out)
            assert res["control"], f"Chrome did not work inside the sandbox, so this test proves nothing: {err[:300]}"
            assert not any(v for k, v in res.items() if k != "control"), res  # every target failed with a net:: error
            await asyncio.sleep(0.3)
            assert victim.hits == 0, "Chrome inside the sandbox reached a host service without the proxy"
    finally:
        victim.close()


async def test_the_host_filesystem_secrets_and_sockets_are_not_visible(tmp_path):
    secret = tmp_path / "backend.env"
    secret.write_text("DATABASE_URL=postgres://user:hunter2@db/prod")
    host_sock_path = tmp_path / "docker.sock"
    host_sock = socket.socket(socket.AF_UNIX)
    host_sock.bind(str(host_sock_path))
    host_sock.listen(1)
    marker = "/tmp/host-only-marker-" + os.urandom(4).hex()
    Path(marker).write_text("x")
    try:
        async with sandboxed() as sb:
            probe = f"""
import os, socket, json
home = {os.path.expanduser('~')!r}
res = {{
  'secret_file': os.path.exists({str(secret)!r}),
  'host_sock_file': os.path.exists({str(host_sock_path)!r}),
  'host_tmp_marker': os.path.exists({marker!r}),
  'docker_sock': os.path.exists('/var/run/docker.sock') or os.path.exists('/run/docker.sock'),
  'dbus': os.path.exists('/run/user') ,
  'home_entries': sorted(os.listdir(home)) if os.path.isdir(home) else [],
  'top': sorted(os.listdir('/')),
}}
print(json.dumps(res))
"""
            _, out, _ = await py(sb, probe)
            res = json.loads(out)
            assert not res["secret_file"] and not res["host_sock_file"] and not res["host_tmp_marker"] and not res["docker_sock"] and not res["dbus"], res
            assert ".ssh" not in res["home_entries"] and ".env" not in res["home_entries"] and "Desktop" not in res["home_entries"], res
            assert set(res["top"]) <= {"bin", "dev", "etc", "home", "lib", "lib32", "lib64", "opt", "proc", "run", "sbin", "tmp", "usr"}, res
    finally:
        host_sock.close()
        os.unlink(marker)


async def test_the_sandbox_sees_only_its_own_processes_and_holds_no_privileges():
    async with sandboxed() as sb:
        _, out, _ = await py(sb, "import os, json\nstatus = open('/proc/self/status').read()\nprint(json.dumps({'pids': sorted(int(p) for p in os.listdir('/proc') if p.isdigit()), 'cap': status.split('CapEff:')[1].split()[0], 'nnp': status.split('NoNewPrivs:')[1].split()[0], 'uid': os.getuid()}))")
        res = json.loads(out)
        assert os.getpid() not in res["pids"] and os.getppid() not in res["pids"], res
        assert len(res["pids"]) < 10, res
        assert res["cap"] == "0000000000000000" and res["nnp"] == "1", res
        assert res["uid"] == os.getuid()  # the same unprivileged user, never root


async def test_the_root_is_read_only_and_tmp_is_private_and_bounded():
    async with sandboxed(sandbox_tmp_mb=8) as sb:
        for path in ("/usr/x", "/etc/x", "/x", "/bin/x"):
            rc, _, err = await py(sb, f"open({path!r}, 'w')")
            assert rc != 0 and "Read-only file system" in err, (path, rc, err)
        _, out, err = await py(sb, "open('/tmp/ok','w').write('fine'); print('wrote')")
        assert out == "wrote", err
        _, out, _ = await py(sb, "try:\n    with open('/tmp/big', 'wb') as f:\n        for _ in range(64):\n            f.write(b'x' * 1024 * 1024); f.flush()\n    print('wrote all')\nexcept OSError as e:\n    print('errno', e.errno)")
        assert out == "errno 28", out  # ENOSPC: the 8 MB tmpfs filled up; the host's disk did not


async def test_the_browser_never_inherits_the_api_processs_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://sentinel-user:sentinel-password@db/x")
    monkeypatch.setenv("LLM_API_KEY", "sk-sentinel-key")
    async with sandboxed() as sb:
        _, out, _ = await py(sb, "import os, glob\nblob = b''.join(open(p, 'rb').read() for p in glob.glob('/proc/[0-9]*/environ') if os.access(p, os.R_OK))\nprint(b'sentinel' in blob, len(os.environ))")
        assert out.startswith("False"), out


async def test_two_sandboxes_share_nothing():
    async with sandboxed() as a, sandboxed() as b:
        await py(a, "open('/tmp/only-in-a','w').write('secret-a')")
        _, out, _ = await py(b, "import os\nprint(os.path.exists('/tmp/only-in-a'), os.path.exists('/run/tp/ctl.sock'))")
        assert out == "False True", out  # b has its OWN control socket, not a's
        assert a.run_dir != b.run_dir


async def test_nothing_inside_can_change_anything_the_host_can_see():
    """A compromised browser must not be able to plant a symlink the host would follow, replace the control socket,
    or fill the host's disk: no host directory is writable from inside."""
    code = """
import os
res = []
for op in (lambda: open('/run/tp/x', 'w'), lambda: os.symlink('/etc/passwd', '/run/tp/y'), lambda: os.unlink('/run/tp/ctl.sock'),
           lambda: os.rename('/run/tp/ctl.sock', '/run/tp/z'), lambda: os.unlink('/run/tp/ready')):
    try: op(); res.append('CHANGED')
    except OSError as e: res.append(str(e.errno))
print(','.join(res))
"""
    async with sandboxed() as sb:
        before = sorted(os.listdir(sb.run_dir))
        _, out, err = await py(sb, code)
        assert out == "30,30,30,30,30", (out, err)  # EROFS
        assert sorted(os.listdir(sb.run_dir)) == before
        shared = [line for line in (await py(sb, "print(open('/proc/self/mountinfo').read())"))[1].splitlines() if str(sb.base.name) in line]
        assert all(" ro," in line or " ro " in line for line in shared), shared


async def test_files_cross_the_boundary_as_bytes_and_a_symlink_is_never_followed_out():
    async with sandboxed() as sb:
        inside = await sb.put("in.html", b"<h1>x</h1>")
        _, out, _ = await py(sb, f"print(open({inside!r}).read())")
        assert out == "<h1>x</h1>"
        await py(sb, f"open({sb.path_for('shot.png')!r}, 'wb').write(b'PNGDATA')")
        assert await sb.fetch("shot.png") == b"PNGDATA"
        await py(sb, f"import os; os.symlink('/etc/passwd', {sb.path_for('link.png')!r})")
        with pytest.raises(SandboxUnavailable, match="transfer failed"):
            await sb.fetch("link.png")
        with pytest.raises(SandboxUnavailable, match="transfer failed"):
            await sb.fetch("../../etc/passwd")  # only a name inside the files directory is ever used


async def test_a_local_document_can_be_printed_to_pdf_from_the_sandbox(tmp_path):
    from app.browser import open_session

    doc = tmp_path / "report.html"
    doc.write_text("<h1>Report</h1>" + "<p>row</p>" * 50)
    async with open_session("report") as b:
        assert b.os_isolated  # type: ignore[attr-defined]
        await b.open_document(doc)
        assert await b.evaluate("document.querySelector('h1').textContent") == "Report"
        await b.pdf(str(tmp_path / "out.pdf"))
    assert (tmp_path / "out.pdf").read_bytes()[:4] == b"%PDF"


async def test_file_size_and_open_file_limits_apply():
    async with sandboxed(sandbox_file_mb=2) as sb:
        _, out, _ = await py(sb, "import resource\nprint(resource.getrlimit(resource.RLIMIT_NOFILE)[0], resource.getrlimit(resource.RLIMIT_CORE)[0])")
        assert out == "4096 0", out
        rc, _, _ = await py(sb, "open('/tmp/big','wb').write(b'x' * (8 * 1024 * 1024))")
        assert rc != 0, "a 8 MB write should have been stopped by the 2 MB file limit"


async def test_memory_limit_kills_a_runaway_process():
    async with sandboxed(sandbox_memory_mb=300) as sb:
        if not sb.cgroup_limits:
            pytest.skip("no systemd user scope on this host: memory is not capped here (reported by sbx.status)")
        rc, out, err = await py(sb, "x = bytearray(900 * 1024 * 1024)\nfor i in range(0, len(x), 4096): x[i] = 1\nprint('survived')", timeout=60)
        assert "survived" not in out and rc != 0, (rc, out, err)


async def test_process_limit_stops_a_fork_bomb():
    async with sandboxed(sandbox_tasks=60) as sb:
        if not sb.cgroup_limits:
            pytest.skip("no systemd user scope on this host: process count is not capped here")
        code = """
import subprocess
procs, failed = [], 0
for i in range(300):
    try: procs.append(subprocess.Popen(['/usr/bin/sleep', '20']))
    except OSError: failed += 1
print(len(procs), failed)
for p in procs: p.kill()
"""
        _, out, err = await py(sb, code, timeout=60)
        started, failed = (int(x) for x in out.split())
        assert failed > 0 and started < 100, (out, err)


async def test_cpu_memory_and_process_caps_are_set_on_the_sandboxs_cgroup():
    async with sandboxed(sandbox_cpu_percent=150, sandbox_memory_mb=500, sandbox_tasks=99) as sb:
        if not sb.cgroup_limits:
            pytest.skip("no systemd user scope on this host: nothing is capped here (reported by sbx.status)")
        assert sb._proc
        cgroup = Path(f"/proc/{sb._proc.pid}/cgroup").read_text().split("::")[1].strip()
        limit = lambda name: Path(f"/sys/fs/cgroup{cgroup}/{name}").read_text().strip()
        assert limit("memory.max") == str(500 * 1024 * 1024) and limit("pids.max") == "99"
        assert limit("cpu.max") == "150000 100000", "the CPU cap was accepted but is not enforced (cpu controller not delegated?)"


async def test_the_sandbox_cleans_up_after_itself():
    sb = Sandbox("cleanup", allow_raw=True)
    await sb.start()
    base = sb.base
    assert base.exists()
    await sb.stop()
    assert not base.exists()
    with pytest.raises(SandboxUnavailable):
        await sb.run(["/usr/bin/true"])


async def test_stopping_is_immediate_and_leaves_no_process_behind():
    """`unshare --fork` ignores SIGTERM while it waits for its child, so a polite stop used to sit out its whole
    10 second timeout: twice per browser session."""
    sb = Sandbox("stop", allow_raw=True)
    await sb.start()
    marker = sb.base.name  # the agent's command line carries its directory
    running = lambda: [p for p in Path("/proc").glob("[0-9]*/cmdline") if marker.encode() in _read(p)]
    assert running()
    await sb.run(["/usr/bin/sh", "-c", "/usr/bin/sleep 300 >/dev/null 2>&1 &"], timeout=10)  # a straggler inside
    started = time.monotonic()
    await sb.stop()
    assert time.monotonic() - started < 3
    for _ in range(50):
        if not running():
            break
        await asyncio.sleep(0.1)
    assert not running()


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:  # the process ended while we were looking
        return b""


# ---------- what people are told ----------


async def test_an_unisolated_job_says_so_in_its_log_and_an_isolated_one_does_not():
    from types import SimpleNamespace

    from app.browser import note_isolation

    lines: list[str] = []

    async def log(message: str) -> None:
        lines.append(message)

    ctx = SimpleNamespace(log=log)
    assert await note_isolation(ctx, SimpleNamespace(os_isolated=True)) is True and not lines
    assert await note_isolation(ctx, SimpleNamespace(os_isolated=False)) is False
    assert "without OS-level isolation" in lines[0]


async def test_settings_report_whether_this_host_isolates_the_browser(db_ready):
    from tests.conftest import make_client

    async with make_client("u1") as client:
        r = await client.get("/api/settings")
    iso = r.json()["browser_isolation"]
    assert iso["available"] is True and iso["mode"] in ("auto", "required") and iso["resource_limits"] in (True, False)


# ---------- the browser adapter on top of the sandbox ----------


async def test_a_real_browser_session_is_isolated_exposes_no_host_port_and_still_works(tmp_path):
    from app.browser.adapters.agent_browser import AgentBrowserSession

    async with AgentBrowserSession() as b:
        assert b.os_isolated and b.sandbox is not None
        assert b.proxy is not None and b.proxy.port == 0 and b.proxy.unix_path, "the proxy must not listen on a TCP port"
        shot = tmp_path / "deep" / "page.png"
        await b.navigate("data:text/html,<h1>isolated</h1>")
        await b.screenshot(str(shot))
        assert shot.read_bytes()[:4] == b"\x89PNG"
        rc, _, _ = await b.sandbox.run(["session", "list"], timeout=20)  # the control channel still works afterwards
        assert rc == 0
    assert not b.sandbox or not b.sandbox.base.exists()


async def test_the_isolated_browser_believes_it_is_online():
    """Chrome calls itself offline when loopback is its only interface, and sites then cover themselves with an
    "no internet connection" screen: every click fails and every screenshot lies. Isolation must not change what the
    page shows. (Found on a real site: AI journeys failed with "element is covered".)"""
    from app.browser.adapters.agent_browser import AgentBrowserSession

    async with AgentBrowserSession() as b:
        assert b.os_isolated
        await b.navigate("data:text/html,<p>x</p>")
        assert await b.evaluate("navigator.onLine") is True


async def test_if_isolation_is_required_and_unavailable_no_browser_starts(monkeypatch):
    from app.browser.adapters.agent_browser import AgentBrowserSession

    async def nope(refresh=False):
        return sbx.Status(False, "unprivileged user namespaces are disabled")

    monkeypatch.setattr(sbx, "status", nope)
    monkeypatch.setattr(sbx, "settings", replace(settings, browser_sandbox="required"))
    b = AgentBrowserSession()
    with pytest.raises(BrowserError, match="isolation is required"):
        async with b:
            pytest.fail("the body must not run")
    assert b.proxy is None or b.proxy._server is None or not b.proxy._server.is_serving()


async def test_in_auto_mode_an_unsupported_host_runs_unisolated_and_says_so(monkeypatch, caplog):
    import logging

    from app.browser.adapters.agent_browser import AgentBrowserSession

    async def nope(refresh=False):
        return sbx.Status(False, "no user namespaces")

    monkeypatch.setattr(sbx, "status", nope)
    monkeypatch.setattr(sbx, "settings", replace(settings, browser_sandbox="auto"))
    caplog.set_level(logging.INFO, logger="testpilot.audit")
    async with AgentBrowserSession() as b:
        assert not b.os_isolated
        await b.navigate("data:text/html,<p>hi</p>")
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "testpilot.audit"]
    assert any(e["event"] == "sandbox.unavailable" and e["running_unisolated"] for e in events)


async def test_if_the_sandbox_dies_mid_session_the_browser_fails_closed_not_open():
    from app.browser.adapters.agent_browser import AgentBrowserSession

    async with AgentBrowserSession() as b:
        await b.navigate("data:text/html,<p>alive</p>")
        assert b.sandbox and b.sandbox._proc
        b.sandbox._proc.kill()
        await b.sandbox._proc.wait()
        with pytest.raises(BrowserError, match="sandbox"):
            await b.navigate("data:text/html,<p>after</p>")
        assert b.os_isolated  # still the sandbox, never a quiet switch to an unisolated browser


async def test_the_unisolated_environment_is_an_allowlist_too(monkeypatch):
    from app.browser.adapters.agent_browser import AgentBrowserSession

    monkeypatch.setenv("DATABASE_URL", "postgres://sentinel")
    monkeypatch.setenv("HTTPS_PROXY", "http://evil.example:3128")
    monkeypatch.setenv("AGENT_BROWSER_FOO", "kept")
    env = AgentBrowserSession()._env()
    assert "DATABASE_URL" not in env and "HTTPS_PROXY" not in env and env["AGENT_BROWSER_FOO"] == "kept"
