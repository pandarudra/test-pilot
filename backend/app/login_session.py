"""Saved logins: the user signs in to their own site inside a TestPilot browser, and we keep what the site gave that
browser (cookies and web storage, never the password) so exploration and tests can reach the pages behind the sign-in.

The saved state is a credential. It is encrypted on disk with a key derived from INTERNAL_AUTH_SECRET, is never served
by any endpoint, and its values are scrubbed from everything the engine records about a logged-in page.

ponytail: one file per project and live login browsers held in this process (like jobs.py). A shared deployment needs
the credential vault of the roadmap: its own key, rotation and an access log.
"""

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from cryptography.fernet import Fernet, InvalidToken

from app import audit
from app.browser import open_session
from app.browser.base import BrowserError, BrowserSession, Capability
from app.config import settings
from app.security.url_guard import check_url, normalize_url, same_site

log = logging.getLogger(__name__)

# Marks a test case that only makes sense with the saved login (it travels in TestCase.preconditions).
AUTH_PRECONDITION = "Requires a saved login session"
VIEWPORT = (1280, 800)
IDLE_SECONDS = 600
MAX_OPEN = 2
REDACTED = "[redacted]"

_LOGIN_FORM_JS = (
    "[...document.querySelectorAll('input[type=password]')].some(e => e.getClientRects().length > 0 "
    "&& getComputedStyle(e).visibility !== 'hidden')"
)


class LoginError(RuntimeError):
    """The saved or in-progress login cannot be used. The message is safe to show."""


@dataclass(frozen=True)
class Saved:
    state: bytes  # agent-browser storage state (JSON)
    url: str  # where the user was when they saved: a page that only a signed-in visitor sees
    saved_at: str

    @property
    def secrets(self) -> list[str]:
        return secrets_of(self.state)


# ---------- storage ----------


def _file(project_uid: str) -> Path:
    return settings.storage_dir / "sessions" / f"{project_uid}.bin"  # "sessions" is not a kind /evidence serves


def _cipher() -> Fernet:
    key = hashlib.sha256(b"testpilot-saved-login:" + settings.internal_auth_secret.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def save(project_uid: str, state: bytes, url: str) -> Saved:
    saved = Saved(state=state, url=url, saved_at=datetime.now(UTC).isoformat())
    path = _file(project_uid)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    blob = _cipher().encrypt(json.dumps({"state": state.decode(), "url": url, "saved_at": saved.saved_at}).encode())
    path.touch(mode=0o600)
    path.write_bytes(blob)
    return saved


def load(project_uid: str) -> Saved | None:
    path = _file(project_uid)
    if not path.is_file():
        return None
    try:
        data = json.loads(_cipher().decrypt(path.read_bytes()))
    except (InvalidToken, ValueError) as exc:
        raise LoginError("The saved login cannot be read (was INTERNAL_AUTH_SECRET changed?). Forget it and log in again.") from exc
    return Saved(state=data["state"].encode(), url=data["url"], saved_at=data["saved_at"])


def forget(project_uid: str) -> None:
    _file(project_uid).unlink(missing_ok=True)


# ---------- redaction ----------


def _strings(value: object):
    """Every string inside a value, looking into JSON documents stored as strings (tokens often hide there)."""
    if isinstance(value, str):
        yield value
        if value[:1] in "{[":
            with contextlib.suppress(ValueError):
                yield from _strings(json.loads(value))
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def secrets_of(state: bytes) -> list[str]:
    data = json.loads(state)
    found = {s for c in data.get("cookies", []) for s in _strings(c.get("value", "")) if len(s) >= 8}
    for origin in data.get("origins", []):
        for item in [*origin.get("localStorage", []), *origin.get("sessionStorage", [])]:
            # Storage also holds harmless preferences; short values would blank ordinary words out of reports.
            found |= {s for s in _strings(item.get("value", "")) if len(s) >= 12}
    found |= {quote(s, safe="") for s in found}
    return sorted(found, key=len, reverse=True)


def redact[T](value: T, secrets: list[str]) -> T:
    """A copy of `value` (text, lists, dicts) with every secret replaced."""
    if isinstance(value, str):
        for s in secrets:
            value = value.replace(s, REDACTED)
    elif isinstance(value, dict):
        return {k: redact(v, secrets) for k, v in value.items()}  # type: ignore[return-value]
    elif isinstance(value, list):
        return [redact(v, secrets) for v in value]  # type: ignore[return-value]
    return value


# ---------- using a saved login ----------


async def shows_login_form(browser: BrowserSession) -> bool:
    return bool(await browser.evaluate(_LOGIN_FORM_JS))


async def restore(browser: BrowserSession, saved: Saved) -> None:
    """Put the saved login into a clean browser and prove it still works, so an expired session can never turn into a
    "successful" run over the login page."""
    from app.executor.runner import settle  # local: the runner imports this module

    await browser.reset_state()
    await browser.load_state(saved.state)  # type: ignore[attr-defined]
    await browser.navigate(saved.url)
    await settle(browser)
    if await shows_login_form(browser):
        raise LoginError("The saved login no longer works (the site asked to sign in again). Log in again from the Login tab.")


# ---------- the interactive login browser ----------


class Interactive:
    def __init__(self, browser: BrowserSession, base_url: str):
        self.browser = browser
        self.base_url = base_url
        self.lock = asyncio.Lock()  # one browser command at a time
        self.last_used = time.monotonic()
        self.reaper: asyncio.Task | None = None


_open: dict[str, Interactive] = {}
_opening = asyncio.Lock()


def is_open(project_uid: str) -> bool:
    return project_uid in _open


def _get(project_uid: str) -> Interactive:
    session = _open.get(project_uid)
    if session is None:
        raise LoginError("No login browser is open for this project (it closes after 10 idle minutes). Open it again.")
    session.last_used = time.monotonic()
    return session


async def _reap(project_uid: str, session: Interactive) -> None:
    while time.monotonic() - session.last_used < IDLE_SECONDS:
        await asyncio.sleep(15)
    audit.event("login.idle_closed", project=project_uid)
    await close(project_uid)


async def start(project_uid: str, base_url: str, url: str | None = None) -> None:
    target = await check_url(url or base_url)
    async with _opening:
        await close(project_uid)
        if len(_open) >= MAX_OPEN:
            raise LoginError("Too many login browsers are open. Save or cancel one first.")
        browser = open_session("execute", pin=target, extra=frozenset({Capability.screenshot, Capability.viewport}))
        await browser.__aenter__()
        try:
            await browser.set_viewport(*VIEWPORT)
            await browser.navigate(target.url)
        except BaseException:
            await browser.close()
            raise
        session = _open[project_uid] = Interactive(browser, base_url)
        session.reaper = asyncio.create_task(_reap(project_uid, session))
    audit.event("login.opened", project=project_uid)


async def act(project_uid: str, kind: str, *, x: float = 0, y: float = 0, text: str = "", key: str = "", dy: int = 0) -> None:
    """One thing the user did in the login page. What they type passes straight to the browser: it is not logged or kept."""
    session = _get(project_uid)
    async with session.lock:
        b = session.browser
        if kind == "click":
            await b.click_at(round(x * VIEWPORT[0]), round(y * VIEWPORT[1]))  # type: ignore[attr-defined]
        elif kind == "type":
            await b.type_text(text)  # type: ignore[attr-defined]
        elif kind == "press":
            await b.press(key)
        elif kind == "scroll":
            await b.scroll("down" if dy > 0 else "up", min(abs(dy), 2000))
        elif kind == "goto":
            await b.navigate((await check_url(text)).url)
        if kind in ("click", "press", "goto"):
            # A screenshot taken while the page is being replaced hangs Chrome's capture for 30 s: let it load first.
            from app.executor.runner import (
                settle,  # local: the runner imports this module
            )

            await settle(b)


async def screen(project_uid: str) -> tuple[bytes, str]:
    """(PNG of the login browser, its current address)."""
    session = _open.get(project_uid)
    if session is None:
        raise LoginError("No login browser is open for this project.")
    async with session.lock:  # looking does not count as activity: an abandoned tab still times out
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "screen.png"
            await session.browser.screenshot(str(path))
            return path.read_bytes(), await session.browser.get_current_url()


async def finish(project_uid: str) -> Saved:
    """Keep the login the user just performed, then close the browser."""
    session = _get(project_uid)
    async with session.lock:
        url = await session.browser.get_current_url()
        if not same_site(url, session.base_url):
            here, site = urlsplit(url).hostname or url, urlsplit(session.base_url).hostname
            raise LoginError(
                f"The browser is on {here}, but this project tests {site}. If the pages you want tested are on {here}, "
                f"create a project with that address and log in there. If {here} is only the sign-in provider, "
                f"finish signing in until you are back on {site}, then save."
            )
        if await shows_login_form(session.browser):
            raise LoginError("A password field is still on the screen. Finish signing in (open any page behind the login), then save.")
        state = await session.browser.save_state()  # type: ignore[attr-defined]
        data = json.loads(state)
        if not data.get("cookies") and not any(o.get("localStorage") or o.get("sessionStorage") for o in data.get("origins", [])):
            raise LoginError("The site has stored nothing in this browser, so there is no login to save. Sign in first.")
        saved = save(project_uid, state, normalize_url(url))
    await close(project_uid)
    audit.event("login.saved", project=project_uid)
    return saved


async def close(project_uid: str) -> None:
    session = _open.pop(project_uid, None)
    if session is None:
        return
    if session.reaper and session.reaper is not asyncio.current_task():
        session.reaper.cancel()
    try:
        await session.browser.close()
    except BrowserError as exc:
        log.warning("closing the login browser failed: %s", exc)


async def close_all() -> None:
    for uid in list(_open):
        await close(uid)
