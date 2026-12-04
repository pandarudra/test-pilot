"""OS-level isolation for the browser: layer 4 of docs/SECURE_BROWSER_NETWORKING.md.

Chrome (and the agent-browser daemon that owns it) run inside a private sandbox made of unprivileged Linux
namespaces (no root, no container runtime needed):

  network   a namespace with its own loopback and a dummy interface that leads nowhere (so Chrome does not claim to
            be offline). No route: a direct connection fails with "Network is unreachable", whatever the page, a
            compromised renderer or a stripped flag tries. IPv4, IPv6, UDP, QUIC, DNS and WebRTC are all covered
            because there is simply nothing to connect through.
  mount     a new root: read-only system directories, private /tmp, no host home directory, no .env files, no docker
            socket, no ssh-agent, no other tenant's files, and no writable host path at all.
  pid       the browser sees only its own processes.
  user      the browser has no capabilities, and cannot gain any (no_new_privs).
  cgroup    memory, process count and optional CPU caps through a systemd user scope (when systemd offers one).
  rlimit    open files, file size, no core dumps.

The only way out is a unix socket to the egress proxy (which applies the address policy). We drive it over a second
unix socket: commands in, results and files (screenshots, PDFs) back as bytes. If anything about the sandbox is wrong, nothing runs: this module never falls
back silently once a session has started.
"""

import asyncio
import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app import audit
from app.config import settings

AGENT = Path(__file__).with_name("sandbox_agent.py")
FILES, MAX_MESSAGE = "/tmp/files", 64 * 1024 * 1024  # must match sandbox_agent.py, which cannot import from the app
RELAY_PORT = 3128  # inside the sandbox's own loopback; every sandbox has its own, so they never collide
SYSTEM_RO = [
    "/usr", "/bin", "/sbin", "/lib", "/lib64", "/lib32", "/etc/alternatives", "/etc/fonts", "/etc/ssl", "/etc/ld.so.cache",
    "/etc/passwd", "/etc/group", "/etc/nsswitch.conf", "/etc/localtime", "/etc/ca-certificates",
]
_CHROME_NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")


class SandboxUnavailable(Exception):
    """The host cannot provide the isolation (or it broke). The message says why and what to do."""


@dataclass(frozen=True)
class Status:
    available: bool
    reason: str
    cgroup_limits: bool = False


_status: Status | None = None


def _native_agent_browser() -> str:
    found = shutil.which(settings.agent_browser_bin)
    if not found:
        raise SandboxUnavailable(f"'{settings.agent_browser_bin}' not found")
    real = os.path.realpath(found)
    with open(real, "rb") as f:
        if f.read(4) == b"\x7fELF":
            return real
    for candidate in sorted(Path(real).parent.glob("agent-browser-linux-*")):  # the npm shim sits next to the real binary
        return str(candidate)
    raise SandboxUnavailable("cannot find the native agent-browser binary (only a node shim was found)")


def _chrome_paths() -> list[str]:
    exe = settings.browser_executable or next((p for n in _CHROME_NAMES if (p := shutil.which(n))), "")
    paths = ["/opt/google"] if os.path.isdir("/opt/google") else []
    if exe:
        paths += [str(Path(os.path.realpath(exe)).parent)]
    return paths


async def _systemd_scope_works() -> bool:
    if not shutil.which("systemd-run"):
        return False
    try:
        proc = await asyncio.create_subprocess_exec(
            "systemd-run", "--user", "--scope", "--quiet", "true", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        return await asyncio.wait_for(proc.wait(), 10) == 0
    except (OSError, TimeoutError):
        return False


def mode() -> str:
    return settings.browser_sandbox if settings.browser_sandbox in ("off", "auto", "required") else "required"


async def status(refresh: bool = False) -> Status:
    """Can this host sandbox the browser? Decided once by really starting (and stopping) a sandbox."""
    global _status
    if _status is not None and not refresh:
        return _status
    if not sys.platform.startswith("linux"):
        _status = Status(False, f"the browser sandbox needs Linux (this is {sys.platform})")
    else:
        sb = Sandbox("probe", allow_raw=True)
        try:
            await sb.start()
            rc, _, err = await sb.run(["/usr/bin/true"], timeout=10)
            _status = Status(rc == 0, "ok" if rc == 0 else f"probe command failed: {err.decode(errors='replace')[:200]}", sb.cgroup_limits)
        except SandboxUnavailable as exc:
            _status = Status(False, str(exc))
        finally:
            await sb.stop()
    audit.event("sandbox.status", available=_status.available, reason=_status.reason, cgroup_limits=_status.cgroup_limits, mode=mode())
    return _status


class Sandbox:
    """One browser session's sandbox. `allow_raw` (tests only, never settable from configuration) lets the host run any
    program inside it, which is how the tests prove what the sandboxed process can and cannot do."""

    def __init__(self, label: str, *, allow_raw: bool = False):
        self.label = label
        self.allow_raw = allow_raw
        self.base = Path(tempfile.mkdtemp(prefix="tp-sbx-"))
        self.run_dir, self.root = self.base / "run", self.base / "root"
        for d in (self.run_dir, self.root):
            d.mkdir(mode=0o700)
        self.proxy_socket = str(self.run_dir / "proxy.sock")
        self.cgroup_limits = False
        self._proc: asyncio.subprocess.Process | None = None
        self._log = self.base / "agent.log"

    async def start(self) -> None:
        for tool in ("unshare",):
            if not shutil.which(tool):
                raise SandboxUnavailable(f"'{tool}' is not installed (util-linux)")
        python = "/usr/bin/python3"
        if not os.path.exists(python):
            raise SandboxUnavailable("/usr/bin/python3 is needed inside the sandbox")
        ab = _native_agent_browser()
        cfg = {
            "root": str(self.root), "run_dir": str(self.run_dir), "uid": os.getuid(), "gid": os.getgid(),
            "ro_binds": [*SYSTEM_RO, ab, *_chrome_paths()], "ab_bin": ab, "relay_port": RELAY_PORT, "allow_raw": self.allow_raw,
            "tmp_mb": settings.sandbox_tmp_mb, "shm_mb": 512, "nofile": 4096, "file_mb": settings.sandbox_file_mb,
            "max_seconds": settings.sandbox_max_seconds, "idle_seconds": 1200,
        }
        prefix: list[str] = []
        if await _systemd_scope_works():
            prefix = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", f"MemoryMax={settings.sandbox_memory_mb}M",
                      "-p", "MemorySwapMax=0", "-p", f"TasksMax={settings.sandbox_tasks}"]
            if settings.sandbox_cpu_percent:
                prefix += ["-p", f"CPUQuota={settings.sandbox_cpu_percent}%"]
            self.cgroup_limits = True
        cmd = [
            *prefix, "unshare", "--user", f"--map-user={os.getuid()}", f"--map-group={os.getgid()}", "--keep-caps",
            "--net", "--pid", "--mount", "--ipc", "--uts", "--fork", "--kill-child", "--",
            python, "-I", str(AGENT), json.dumps(cfg),
        ]
        # A clean environment: nothing from the API process (database URL, API keys, tokens) reaches the browser.
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"}
        if prefix:  # systemd-run --user must find the user's manager; these two variables are all it needs
            runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
            env["XDG_RUNTIME_DIR"] = runtime
            env["DBUS_SESSION_BUS_ADDRESS"] = os.environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path={runtime}/bus"
        log = os.open(self._log, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            self._proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL, stdout=log, stderr=log, env=env)
        finally:
            os.close(log)
        for _ in range(200):  # up to 20 s
            if (self.run_dir / "ready").exists():
                audit.event("sandbox.started", scope=self.label, cgroup_limits=self.cgroup_limits)
                return
            failed = self.run_dir / "failed"
            if failed.exists() or self._proc.returncode is not None:
                reason = failed.read_text() if failed.exists() else self._diagnostics()
                raise SandboxUnavailable(f"the sandbox did not start: {reason}")
            await asyncio.sleep(0.1)
        raise SandboxUnavailable(f"the sandbox did not become ready in 20 s: {self._diagnostics()}")

    def _diagnostics(self) -> str:
        with contextlib.suppress(OSError):
            text = self._log.read_text(errors="replace").strip()
            if text:
                return text[-400:]
        return f"exit code {self._proc.returncode if self._proc else '?'}; are unprivileged user namespaces enabled?"

    async def run(self, argv: list[str], *, stdin: str | None = None, timeout: float = 45, env: dict[str, str] | None = None) -> tuple[int, bytes, bytes]:
        """Run `agent-browser <argv>` (or, in tests, any program) inside the sandbox."""
        reply = await self._request({"argv": argv, "stdin": stdin, "timeout": timeout, "env": env or {}}, timeout)
        return reply["rc"], base64.b64decode(reply["out"]), base64.b64decode(reply["err"])

    async def put(self, name: str, data: bytes) -> str:
        """Hand the browser a file; returns its path inside the sandbox."""
        return (await self._transfer({"put": name, "data": base64.b64encode(data).decode()}))["path"]

    async def fetch(self, name: str) -> bytes:
        """Take back a file the browser wrote to `self.path_for(name)`. The bytes are untrusted."""
        return base64.b64decode((await self._transfer({"fetch": name}))["out"])

    @staticmethod
    def path_for(name: str) -> str:
        return f"{FILES}/{name}"

    async def _transfer(self, message: dict) -> dict:
        reply = await self._request(message, 30)
        if reply["rc"] != 0:
            raise SandboxUnavailable(f"file transfer failed: {base64.b64decode(reply['err']).decode(errors='replace')[:300]}")
        return reply

    async def _request(self, message: dict, timeout: float) -> dict:
        if self._proc is None or self._proc.returncode is not None:
            raise SandboxUnavailable("the sandbox is not running")
        try:
            reader, writer = await asyncio.open_unix_connection(str(self.run_dir / "ctl.sock"), limit=MAX_MESSAGE)
            try:
                writer.write((json.dumps(message) + "\n").encode())
                await writer.drain()
                reply = json.loads(await asyncio.wait_for(reader.readline(), timeout + 15))
            finally:
                writer.close()
            if not isinstance(reply, dict) or not isinstance(reply.get("rc"), int):
                raise TypeError("malformed reply")
        except (OSError, TimeoutError, TypeError, ValueError) as exc:
            raise SandboxUnavailable(f"lost contact with the sandbox: {type(exc).__name__}: {exc}") from exc
        return reply

    async def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc and proc.returncode is None:
            # SIGKILL at once: `unshare --fork` ignores SIGTERM while it waits, and there is nothing to flush (the browser
            # was already asked to close). --kill-child then kills the agent, pid 1 of the namespace, and with it everything.
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
        audit.event("sandbox.stopped", scope=self.label)
        shutil.rmtree(self.base, ignore_errors=True)


def has_run_in_sandbox_support() -> bool:
    """Cheap, synchronous hint for tests: is the machinery even installed?"""
    return sys.platform.startswith("linux") and bool(shutil.which("unshare")) and bool(shutil.which("agent-browser")) and subprocess.run(
        ["unshare", "--user", "--net", "true"], capture_output=True, timeout=10, check=False
    ).returncode == 0
