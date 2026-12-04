"""Engine selection: pick an engine by the capabilities a task needs, never by assumption."""

import os
from collections import Counter

from app.browser.adapters.agent_browser import AgentBrowserSession
from app.browser.base import ENGINES, BrowserSession, Capability, UnsupportedCapability
from app.config import settings
from app.security.url_guard import Target

# What each kind of work needs from the browser.
PURPOSES: dict[str, frozenset[Capability]] = {
    "explore": frozenset({Capability.navigate, Capability.evaluate, Capability.snapshot}),
    "execute": frozenset({Capability.navigate, Capability.interact, Capability.evaluate}),
    "visual": frozenset({Capability.navigate, Capability.screenshot, Capability.viewport}),
    "report": frozenset({Capability.navigate, Capability.pdf}),
}


def select_engine(purpose: str, extra: frozenset[Capability] = frozenset()) -> str:
    """Preferred engine for this purpose (env EXPLORE_ENGINE etc.) if it can do the job, else chrome."""
    needed = PURPOSES[purpose] | extra
    preferred = os.getenv(f"{purpose.upper()}_ENGINE", settings.browser_engine)
    for name in (preferred, "chrome"):
        engine = ENGINES.get(name)
        if engine and needed <= engine.capabilities:
            return name
    raise UnsupportedCapability(f"No engine supports {sorted(needed)}")


def open_session(purpose: str, pin: Target | None = None, extra: frozenset[Capability] = frozenset()) -> BrowserSession:
    return AgentBrowserSession(engine=select_engine(purpose, extra), pin=pin)


async def note_isolation(ctx, browser) -> bool:
    """Was this browser isolated by the operating system? If not, say so in the job's log."""
    isolated = bool(getattr(browser, "os_isolated", False))
    if not isolated:
        await ctx.log(
            "Warning: this browser is running without OS-level isolation (see Settings). The egress proxy still applies; "
            "only test sites you trust."
        )
    return isolated


async def log_egress(ctx, browser) -> None:
    """Say, in the run log, what the egress policy refused. These are not defects of the site under test."""
    proxy = getattr(browser, "proxy", None)
    if proxy and proxy.stats.denied:
        reasons = ", ".join(f"{code} x{n}" for code, n in Counter(d["code"] for d in proxy.stats.denials).most_common(5))
        await ctx.log(
            f"Egress policy blocked {proxy.stats.denied} outbound request(s) from the pages under test ({reasons}). "
            "They were not counted as defects of the site."
        )
