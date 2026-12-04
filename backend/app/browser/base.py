"""Browser abstraction: capability-checked interface every engine adapter implements."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Self


class Capability(StrEnum):
    navigate = "navigate"
    snapshot = "snapshot"  # accessibility tree with element refs
    interact = "interact"  # click / fill / type / press / scroll
    evaluate = "evaluate"  # run JS for DOM inspection
    screenshot = "screenshot"
    viewport = "viewport"  # real layout at a chosen size (responsive tests)
    console = "console"
    network = "network"
    a11y_audit = "a11y_audit"
    pdf = "pdf"


ALL_CAPABILITIES = frozenset(Capability)


@dataclass(frozen=True)
class EngineInfo:
    name: str
    capabilities: frozenset[Capability]
    verified: bool  # exercised by TestPilot's own test suite on this codebase
    notes: str = ""


# ponytail: only chrome is verified by tests. The others are declared from agent-browser's
# docs with conservative capability sets; flip `verified` after running tests/ against them.
ENGINES: dict[str, EngineInfo] = {
    "chrome": EngineInfo("chrome", ALL_CAPABILITIES, True, "Full fidelity; default for everything."),
    "lightpanda": EngineInfo(
        "lightpanda",
        frozenset({Capability.navigate, Capability.snapshot, Capability.interact, Capability.evaluate,
                   Capability.console, Capability.network}),
        False,
        "Headless, no renderer: fast exploration only. No screenshots, layout or PDF.",
    ),
    "obscura": EngineInfo(
        "obscura",
        frozenset({Capability.navigate, Capability.snapshot, Capability.interact, Capability.evaluate}),
        False,
        "Experimental agent-browser engine; capabilities unverified.",
    ),
    "firefox": EngineInfo(
        "firefox",
        ALL_CAPABILITIES - {Capability.a11y_audit},
        False,
        "Firefox 150+ over WebDriver BiDi; axe audit requires CDP.",
    ),
}


class BrowserError(RuntimeError):
    """The browser or automation layer failed (not a defect in the site under test)."""

    def __init__(self, message: str, command: str = "", stale_ref: bool = False):
        super().__init__(message)
        self.command = command
        self.stale_ref = stale_ref


class UnsupportedCapability(BrowserError):
    pass


@dataclass
class PageInfo:
    url: str
    title: str


@dataclass
class Snapshot:
    tree: str
    refs: dict[str, dict[str, Any]] = field(default_factory=dict)


class BrowserSession(ABC):
    engine: EngineInfo

    def require(self, cap: Capability) -> None:
        if cap not in self.engine.capabilities:
            raise UnsupportedCapability(f"Engine '{self.engine.name}' does not support '{cap}'.")

    @abstractmethod
    async def launch(self) -> None: ...
    @abstractmethod
    async def close(self) -> None: ...
    @abstractmethod
    async def navigate(self, url: str) -> PageInfo: ...
    @abstractmethod
    async def get_snapshot(self, interactive_only: bool = True) -> Snapshot: ...
    @abstractmethod
    async def get_page_info(self) -> PageInfo: ...
    @abstractmethod
    async def evaluate(self, script: str) -> Any: ...
    @abstractmethod
    async def click(self, selector: str) -> None: ...
    @abstractmethod
    async def fill(self, selector: str, value: str) -> None: ...
    @abstractmethod
    async def type(self, selector: str, text: str) -> None: ...
    @abstractmethod
    async def press(self, key: str) -> None: ...
    @abstractmethod
    async def scroll(self, direction: str = "down", pixels: int = 300) -> None: ...
    @abstractmethod
    async def wait_for_text(self, text: str, timeout_ms: int = 10000) -> None: ...
    @abstractmethod
    async def wait_for_load(self) -> None: ...
    @abstractmethod
    async def is_state(self, selector: str, state: str) -> bool: ...
    @abstractmethod
    async def set_viewport(self, width: int, height: int) -> None: ...
    @abstractmethod
    async def screenshot(self, path: str, full_page: bool = False) -> str: ...
    @abstractmethod
    async def pdf(self, path: str) -> str: ...
    @abstractmethod
    async def get_console_errors(self) -> list[str]: ...
    @abstractmethod
    async def get_network_events(self) -> list[dict[str, Any]]: ...
    @abstractmethod
    async def clear_observations(self) -> None: ...
    @abstractmethod
    async def a11y_audit(self) -> list[dict[str, Any]]: ...

    async def open_document(self, path: Path) -> PageInfo:
        """Open a local file we generated ourselves (never a path that came from a page or a user)."""
        return await self.navigate(path.as_uri())

    async def reset_state(self) -> None:
        """Forget cookies and local/session storage, so one test cannot leak state (a login, a cart) into the next.
        Storage is cleared on the page the browser is on now; navigate afterwards. Adapters add cookie clearing."""
        if Capability.evaluate in self.engine.capabilities:
            await self.evaluate("(() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} return 1; })()")

    async def get_current_url(self) -> str:
        return (await self.get_page_info()).url

    async def get_title(self) -> str:
        return (await self.get_page_info()).title

    async def get_session_state(self) -> dict[str, Any]:
        return {"engine": self.engine.name}

    async def __aenter__(self) -> Self:
        try:
            await self.launch()
        except BaseException:
            # `async with` does not call __aexit__ when __aenter__ raises, so a cancelled or failed launch would leave
            # the browser daemon (and the egress proxy) running.
            await self.close()
            raise
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()
