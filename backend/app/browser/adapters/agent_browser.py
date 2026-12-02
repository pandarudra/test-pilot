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
from typing import Any

from app.browser.base import (
    ENGINES,
    BrowserError,
    BrowserSession,
    Capability,
    PageInfo,
    Snapshot,
)
from app.config import settings
from app.security.url_guard import Target

log = logging.getLogger(__name__)

_STALE_MARKERS = ("no longer loaded", "Ref not found", "Stale ref", "Element not found: @")


class AgentBrowserSession(BrowserSession):
    def __init__(self, engine: str | None = None, pin: Target | None = None, idle_timeout: str = "15m"):
        name = engine or settings.browser_engine
        if name not in ENGINES:
            raise BrowserError(f"Unknown browser engine '{name}'")
        self.engine = ENGINES[name]
        self.session_id = f"tp-{uuid.uuid4().hex[:12]}"
        self._pin = pin
        self._idle_timeout = idle_timeout
        self._launched = False

    # ---------- plumbing ----------

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["AGENT_BROWSER_NO_VERSION_CHECK"] = "1"
        if settings.browser_executable:
            env["AGENT_BROWSER_EXECUTABLE_PATH"] = settings.browser_executable
        return env

    async def _run(self, *args: str, stdin: str | None = None, timeout: float | None = None) -> dict[str, Any]:
        cmd = [settings.agent_browser_bin, "--session", self.session_id, "--json", *args]
        timeout = timeout or settings.browser_command_timeout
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

    # ---------- lifecycle ----------

    async def launch(self) -> None:
        args = ["--idle-timeout", self._idle_timeout]
        if self.engine.name != "chrome":
            args += ["--engine", self.engine.name]
        if self._pin and self.engine.name == "chrome":
            # DNS-rebinding guard: Chrome resolves the target host only to the IP we validated.
            args += ["--args", f"--host-resolver-rules=MAP {self._pin.host} {self._pin.ip}"]
        self._launched = True  # set first: a failed or timed-out launch can still leave a daemon to close
        await self._run(*args, "open")

    async def close(self) -> None:
        if not self._launched:
            return
        self._launched = False
        try:
            await self._run("close", timeout=20)
        except BrowserError as exc:  # daemon already gone; idle-timeout reaps anything left
            log.warning("closing session %s failed: %s", self.session_id, exc)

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
        await self._run("screenshot", *(["--full"] if full_page else []), path)
        return path

    async def pdf(self, path: str) -> str:
        self.require(Capability.pdf)
        await self._run("pdf", path)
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
        return [
            {
                "url": r.get("url", ""),
                "method": r.get("method", ""),
                "status": r.get("status"),
                "resource_type": r.get("resourceType", ""),
                "failure": r.get("errorText") or r.get("failure"),
            }
            for r in data.get("requests", [])
        ]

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

    async def get_session_state(self) -> dict[str, Any]:
        return {"engine": self.engine.name, "session_id": self.session_id, "launched": self._launched}
