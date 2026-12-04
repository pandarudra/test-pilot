"""agent-browser (vercel-labs) adapter.

Each command is one `agent-browser --session <id> --json ...` subprocess talking to a
per-session daemon that owns an isolated browser. Arguments are always passed as a
list (no shell), and user/page-controlled values go after `--` so they can never be
read as flags.
"""

import asyncio
import contextlib
import json
import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from app import audit
from app.browser.base import (
    ENGINES,
    BrowserError,
    BrowserSession,
    Capability,
    PageInfo,
    Snapshot,
)
from app.config import settings
from app.security import sandbox as sbx
from app.security.egress_proxy import EgressProxy, Limits
from app.security.netpolicy import EgressPolicy, Resolver
from app.security.url_guard import Target

log = logging.getLogger(__name__)

# The browser process gets these and nothing else from the API's environment: DATABASE_URL, API keys and the like must
# never be readable by a page's renderer through its parent. (Proxy variables are deliberately absent: they would bypass ours.)
_ENV_ALLOW = {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"}
_STALE_MARKERS = ("no longer loaded", "Ref not found", "Stale ref", "Element not found: @")


def _destination(url: str) -> tuple[str, int]:
    p = urlsplit(url)
    try:
        port = p.port or (443 if p.scheme in ("https", "wss") else 80)
    except ValueError:
        port = 0
    return (p.hostname or "").lower(), port


class AgentBrowserSession(BrowserSession):
    def __init__(
        self,
        engine: str | None = None,
        pin: Target | None = None,
        idle_timeout: str = "15m",
        allow_exact: frozenset[tuple[str, int]] = frozenset(),
        label: str = "",
        resolver: Resolver | None = None,
    ):
        name = engine or settings.browser_engine
        if name not in ENGINES:
            raise BrowserError(f"Unknown browser engine '{name}'")
        self.engine = ENGINES[name]
        self.session_id = f"tp-{uuid.uuid4().hex[:12]}"
        self._pin = pin  # kept for callers; the proxy resolves and pins every destination itself
        self._idle_timeout = idle_timeout
        self._launched = False
        self._allow_exact = allow_exact
        self._label = label or self.session_id
        self._resolver = resolver  # tests inject a fake DNS; production always uses the system resolver
        self.proxy: EgressProxy | None = None
        self.sandbox: sbx.Sandbox | None = None

    # ---------- plumbing ----------

    def _env(self) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k in _ENV_ALLOW or k.startswith("AGENT_BROWSER_")}
        env["AGENT_BROWSER_NO_VERSION_CHECK"] = "1"
        if self.proxy:
            # Environment, not command-line flags, so a daemon or Chrome that is restarted by ANY later command
            # (idle timeout, crash) comes back with the same network configuration.
            env["AGENT_BROWSER_PROXY"] = self._proxy_url + "/"
            env["AGENT_BROWSER_ARGS"] = "\n".join(self._chrome_flags())
        if settings.browser_executable:
            env["AGENT_BROWSER_EXECUTABLE_PATH"] = settings.browser_executable
        return env

    @property
    def _proxy_url(self) -> str:
        """Where Chrome finds the proxy: the sandbox's own loopback relay, or the host proxy's port."""
        assert self.proxy
        return f"http://127.0.0.1:{sbx.RELAY_PORT}" if self.sandbox else self.proxy.url

    @property
    def os_isolated(self) -> bool:
        return self.sandbox is not None

    def _parse(self, args: tuple[str, ...], out: bytes, err: bytes) -> dict[str, Any]:
        try:
            payload = json.loads(out.decode() or "{}")
        except json.JSONDecodeError as exc:
            raise BrowserError(
                f"Unparseable agent-browser output: {(out or err).decode(errors='replace')[:300]}", command=args[0]
            ) from exc
        if not payload.get("success"):
            msg = payload.get("error") or err.decode(errors="replace").strip() or "unknown browser error"
            raise BrowserError(msg, command=args[0], stale_ref=any(m in msg for m in _STALE_MARKERS))
        return payload.get("data") or {}

    async def _run_sandboxed(self, args: tuple[str, ...], stdin: str | None, timeout: float) -> dict[str, Any]:
        assert self.sandbox
        env = {k: v for k, v in self._env().items() if k.startswith("AGENT_BROWSER_")}
        try:
            rc, out, err = await self.sandbox.run(["--session", self.session_id, "--json", *args], stdin=stdin, timeout=timeout, env=env)
        except sbx.SandboxUnavailable as exc:  # never fall back to an unisolated browser once a session has started
            raise BrowserError(f"The browser sandbox failed: {exc}", command=args[0]) from exc
        if rc == -9:
            raise BrowserError(f"Browser command timed out after {timeout:.0f}s", command=args[0])
        return self._parse(args, out, err)

    async def _run(self, *args: str, stdin: str | None = None, timeout: float | None = None) -> dict[str, Any]:
        timeout = timeout or settings.browser_command_timeout
        if self.sandbox:
            return await self._run_sandboxed(args, stdin, timeout)
        cmd = [settings.agent_browser_bin, "--session", self.session_id, "--json", *args]
        # Output goes to temp files, not pipes: the first command starts a long-lived daemon that
        # can inherit the pipe and keep it open, so reading a pipe to EOF would hang until it exits.
        with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                    stdout=out_f,
                    stderr=err_f,
                    env=self._env(),
                )
            except FileNotFoundError as exc:
                raise BrowserError(
                    f"'{settings.agent_browser_bin}' not found. Install it with: npm i -g agent-browser"
                ) from exc
            try:
                if stdin is not None and proc.stdin:
                    proc.stdin.write(stdin.encode())
                    await proc.stdin.drain()
                    proc.stdin.close()
                await asyncio.wait_for(proc.wait(), timeout)
            except TimeoutError as exc:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
                raise BrowserError(f"Browser command timed out after {timeout:.0f}s", command=args[0]) from exc
            except asyncio.CancelledError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                raise
            out_f.seek(0)
            err_f.seek(0)
            out, err = out_f.read(), err_f.read()
        return self._parse(args, out, err)

    async def _to_file(self, command: str, flags: list[str], path: str, suffix: str) -> None:
        """Commands that write a file. A sandboxed browser writes inside the sandbox; we copy the bytes out."""
        if not self.sandbox:
            await self._run(command, *flags, path)
            return
        name = f"{uuid.uuid4().hex}{suffix}"
        await self._run(command, *flags, self.sandbox.path_for(name))
        try:
            data = await self.sandbox.fetch(name)
        except sbx.SandboxUnavailable as exc:
            raise BrowserError(f"The browser sandbox failed: {exc}", command=command) from exc
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        Path(path).write_bytes(data)

    async def open_document(self, path: Path) -> PageInfo:
        if not self.sandbox:
            return await super().open_document(path)
        try:
            inside = await self.sandbox.put(f"{uuid.uuid4().hex}{path.suffix}", path.read_bytes())
        except sbx.SandboxUnavailable as exc:
            raise BrowserError(f"The browser sandbox failed: {exc}", command="open") from exc
        return await self.navigate(Path(inside).as_uri())

    # ---------- lifecycle ----------

    def _chrome_flags(self) -> list[str]:
        assert self.proxy
        return [
            f"--proxy-server={self._proxy_url}",
            # Chrome never proxies loopback and link-local destinations unless told to. This removes that rule, so
            # http://127.0.0.1/ and http://169.254.169.254/ reach the proxy, which refuses them.
            "--proxy-bypass-list=<-loopback>",
            # The browser resolves nothing itself: any lookup that is not the proxy's own address fails.
            "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
            "--disable-quic",  # UDP does not go through an HTTP proxy
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            "--webrtc-ip-handling-policy=disable_non_proxied_udp",
            "--disable-features=DnsOverHttps,AsyncDns,WebTransport",
            "--disable-background-networking",  # no component updater, safe-browsing or sync traffic of its own
            "--disable-component-update",
            "--no-pings",
        ]

    async def launch(self) -> None:
        if self.engine.name != "chrome":
            # Fail closed: the egress rules are only implemented for Chrome. Never run another engine unfiltered.
            raise BrowserError(f"Engine '{self.engine.name}' cannot be used: egress filtering is only supported for chrome.")
        self.proxy = EgressProxy(
            EgressPolicy(
                allow_private=settings.allow_private_targets,
                allow_websockets=settings.egress_allow_websockets,
                allow_exact=self._allow_exact,
            ),
            label=self._label,
            resolver=self._resolver,
            limits=Limits(
                max_connections=settings.egress_max_connections,
                idle_timeout=settings.egress_idle_timeout,
                max_conn_bytes=settings.egress_max_conn_bytes,
                max_session_bytes=settings.egress_max_session_bytes,
            ),
        )
        mode = sbx.mode()
        if mode != "off":
            st = await sbx.status()
            if st.available:
                self.sandbox = sbx.Sandbox(self._label)
            elif mode == "required":
                raise BrowserError(f"Browser isolation is required (BROWSER_SANDBOX=required) but this host cannot provide it: {st.reason}")
            else:
                audit.event("sandbox.unavailable", scope=self._label, reason=st.reason, running_unisolated=True)
        if self.sandbox:
            await self.proxy.start(unix_path=self.sandbox.proxy_socket)
            self.proxy.extra_self_ports.add(sbx.RELAY_PORT)
            self._launched = True  # set first: a failed launch still has a sandbox and a proxy to tear down
            try:
                await self.sandbox.start()
            except sbx.SandboxUnavailable as exc:
                raise BrowserError(f"The browser sandbox could not start: {exc}") from exc
        else:
            await self.proxy.start()
            self._launched = True  # set first: a failed or timed-out launch can still leave a daemon to close
        await self._run("--idle-timeout", self._idle_timeout, "open")

    async def close(self) -> None:
        if not self._launched:
            return
        self._launched = False
        try:
            await self._run("close", timeout=20)
        except BrowserError as exc:  # daemon already gone; idle-timeout reaps anything left
            log.warning("closing session %s failed: %s", self.session_id, exc)
        finally:
            if self.proxy:
                await self.proxy.stop()
            if self.sandbox:
                await self.sandbox.stop()  # kills every process the browser started, whatever state they are in

    # ---------- navigation / reading ----------

    async def navigate(self, url: str) -> PageInfo:
        self.require(Capability.navigate)
        data = await self._run("open", "--", url)
        return PageInfo(url=data.get("url", url), title=data.get("title", ""))

    async def get_snapshot(self, interactive_only: bool = True) -> Snapshot:
        self.require(Capability.snapshot)
        data = await self._run("snapshot", *(["-i"] if interactive_only else ["-c"]), "-u")
        return Snapshot(tree=data.get("snapshot", ""), refs=data.get("refs", {}))

    async def evaluate(self, script: str) -> Any:
        self.require(Capability.evaluate)
        data = await self._run("eval", "--stdin", stdin=script)
        return data.get("result")

    async def get_page_info(self) -> PageInfo:
        raw = await self.evaluate("JSON.stringify([location.href, document.title])")
        url, title = json.loads(raw)
        return PageInfo(url=url, title=title)

    # ---------- interaction ----------

    async def click(self, selector: str) -> None:
        self.require(Capability.interact)
        await self._run("click", "--", selector)

    async def fill(self, selector: str, value: str) -> None:
        self.require(Capability.interact)
        await self._run("fill", selector, "--", value)

    async def type(self, selector: str, text: str) -> None:
        self.require(Capability.interact)
        await self._run("type", selector, "--", text)

    async def press(self, key: str) -> None:
        self.require(Capability.interact)
        await self._run("press", "--", key)

    async def scroll(self, direction: str = "down", pixels: int = 300) -> None:
        self.require(Capability.interact)
        await self._run("scroll", direction, str(pixels))

    async def wait_for_text(self, text: str, timeout_ms: int = 10000) -> None:
        await self._run("wait", "--timeout", str(timeout_ms), "--text", text, timeout=timeout_ms / 1000 + 15)

    async def wait_for_load(self) -> None:
        await self._run("wait", "--load", "load")

    async def is_state(self, selector: str, state: str) -> bool:
        if state == "exists":
            return int((await self._run("get", "count", selector)).get("count", 0)) > 0
        if state in ("visible", "hidden"):
            visible = bool((await self._run("is", "visible", selector)).get("visible"))
            return visible if state == "visible" else not visible
        if state in ("enabled", "disabled"):
            enabled = bool((await self._run("is", "enabled", selector)).get("enabled"))
            return enabled if state == "enabled" else not enabled
        raise BrowserError(f"Unknown element state '{state}'")

    async def set_viewport(self, width: int, height: int) -> None:
        self.require(Capability.viewport)
        await self._run("set", "viewport", str(width), str(height))

    # ---------- evidence ----------

    async def screenshot(self, path: str, full_page: bool = False) -> str:
        self.require(Capability.screenshot)
        await self._to_file("screenshot", [*(["--full"] if full_page else [])], path, ".png")
        return path

    async def pdf(self, path: str) -> str:
        self.require(Capability.pdf)
        await self._to_file("pdf", [], path, ".pdf")
        return path

    async def get_console_errors(self) -> list[str]:
        if Capability.console not in self.engine.capabilities:
            return []
        console = await self._run("console")
        errors = await self._run("errors")
        out = [m.get("text", "") for m in console.get("messages", []) if m.get("type") == "error"]
        out += [e.get("text", "") for e in errors.get("errors", [])]
        return [t[:2000] for t in out if t]

    async def get_network_events(self) -> list[dict[str, Any]]:
        if Capability.network not in self.engine.capabilities:
            return []
        data = await self._run("network", "requests")
        refused = self._refused_destinations()
        return [
            {
                "url": r.get("url", ""),
                "method": r.get("method", ""),
                "status": r.get("status"),
                "resource_type": r.get("resourceType", ""),
                "failure": r.get("errorText") or r.get("failure"),
            }
            for r in data.get("requests", [])
            if _destination(r.get("url", "")) not in refused
        ]

    def _refused_destinations(self) -> set[tuple[str, int]]:
        """Destinations the egress policy refused. Those requests failed because TestPilot blocked them, so they are
        not evidence about the site and must never become a "failed request" defect; they are reported as blocked
        egress (`proxy.stats.denials`, the run log, the audit log) instead."""
        return {(d["host"].lower(), d["port"]) for d in self.proxy.stats.denials} if self.proxy else set()

    async def clear_observations(self) -> None:
        if Capability.console in self.engine.capabilities:
            await self._run("console", "--clear")
            await self._run("errors", "--clear")
        if Capability.network in self.engine.capabilities:
            await self._run("network", "requests", "--clear")

    async def a11y_audit(self) -> list[dict[str, Any]]:
        self.require(Capability.a11y_audit)
        data = await self._run("a11y", timeout=90)
        return [
            {
                "id": v.get("id"),
                "impact": v.get("impact"),
                "help": v.get("help"),
                "help_url": v.get("helpUrl"),
                "nodes": v.get("nodeCount", len(v.get("nodes", []))),
                "targets": [n.get("target") for n in v.get("nodes", [])[:5]],
            }
            for v in data.get("violations", [])
        ]

    async def reset_state(self) -> None:
        await self._run("cookies", "clear")  # all origins, including HttpOnly cookies that scripts cannot see
        await super().reset_state()

    # ---------- saved logins and the interactive login page ----------

    async def save_state(self) -> bytes:
        """Cookies (HttpOnly too) and web storage of every origin visited, as agent-browser's state JSON."""
        with tempfile.TemporaryDirectory() as tmp:  # 0700: this file holds a login
            path = Path(tmp) / "state.json"
            await self._to_file("state", ["save"], str(path), ".json")
            return path.read_bytes()

    async def load_state(self, state: bytes) -> None:
        if self.sandbox:
            try:
                inside = await self.sandbox.put(f"{uuid.uuid4().hex}.json", state)
            except sbx.SandboxUnavailable as exc:
                raise BrowserError(f"The browser sandbox failed: {exc}", command="state") from exc
            await self._run("state", "load", inside)
            return
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_bytes(state)
            await self._run("state", "load", str(path))

    async def click_at(self, x: int, y: int) -> None:
        await self._run("mouse", "move", str(x), str(y))
        await self._run("mouse", "down")
        await self._run("mouse", "up")

    async def type_text(self, text: str) -> None:
        """Type into whatever has focus."""
        await self._run("keyboard", "type", "--", text)

    async def get_session_state(self) -> dict[str, Any]:
        return {"engine": self.engine.name, "session_id": self.session_id, "launched": self._launched}
