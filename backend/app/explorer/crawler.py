"""Bounded website explorer: BFS over same-site pages, one isolated browser session."""

import hashlib
import json
import logging
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select

from app import login_session
from app.browser import log_egress, note_isolation, open_session
from app.browser.base import BrowserError, BrowserSession, Capability
from app.config import settings
from app.db import SessionLocal
from app.jobs import JobContext
from app.login_session import redact
from app.models import DiscoveredPage, Exploration, Project
from app.security.url_guard import UnsafeURLError, check_url, normalize_url, same_site
from app.storage import new_path

log = logging.getLogger(__name__)

EXTRACT_JS = (Path(__file__).parent / "extract.js").read_text()
SKIP_EXTENSIONS = {
    ".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".mp4", ".mp3",
    ".css", ".js", ".json", ".xml", ".ico", ".woff", ".woff2", ".dmg", ".exe", ".tar", ".gz",
}
# Never follow links that look like they change or destroy state.
DESTRUCTIVE_WORDS = ("logout", "log-out", "log out", "signout", "sign-out", "sign out", "delete", "remove", "unsubscribe", "destroy")


def should_follow(url: str, base_url: str) -> bool:
    if not same_site(url, base_url):
        return False
    path = urlsplit(url).path.lower()
    if Path(path).suffix in SKIP_EXTENSIONS:
        return False
    return not any(w in path for w in DESTRUCTIVE_WORDS)


def classify_page(inv: dict) -> str:
    fields = [f for form in inv.get("forms", []) for f in form.get("fields", [])]
    types = {f.get("type") for f in fields}
    text = " ".join([inv.get("title", ""), *(h["text"] for h in inv.get("headings", []))]).lower()
    if "password" in types:
        return "signup" if any(w in text for w in ("sign up", "register", "create account")) else "login"
    if any(w in text for w in ("contact", "get in touch")) and fields:
        return "contact"
    if "search" in types or any("search" in (f.get("name") or "") for f in fields):
        return "search"
    if fields:
        return "form"
    if len(inv.get("links", [])) > 40:
        return "listing"
    return "content"


def content_key(inv: dict) -> str:
    """Pages with the same title, headings, links and forms are one page (e.g. / and /index.html)."""
    parts = [
        inv.get("title", ""),
        *(h["text"] for h in inv.get("headings", [])),
        *sorted(link["href"] for link in inv.get("links", [])),
        *(f["selector"] for f in inv.get("forms", [])),
        inv.get("text_sample", "")[:500],
    ]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def document_status(events: list[dict], url: str) -> int | None:
    """HTTP status of the main document we navigated to (last Document response for that URL)."""
    want = normalize_url(url)
    docs = [e for e in events if e.get("resource_type") == "Document" and e.get("status")]
    for e in reversed(docs):
        if normalize_url(e["url"]) == want:
            return e["status"]
    return docs[-1]["status"] if docs else None


def failed_requests(events: list[dict]) -> list[dict]:
    return [e for e in events if (e.get("status") or 0) >= 400 or e.get("failure")][:50]


async def inspect_page(browser: BrowserSession, url: str) -> tuple[dict, dict]:
    """Navigate and collect everything we know about one page. Returns (inventory, observations)."""
    from app.executor.runner import settle  # local: runner pulls in the AI and bug modules

    await browser.clear_observations()
    await browser.navigate(url)
    await settle(browser)
    inv = json.loads(await browser.evaluate(EXTRACT_JS))
    snap = await browser.get_snapshot(interactive_only=False)
    events = await browser.get_network_events()
    obs = {
        "accessibility_tree": snap.tree[:30000],
        "http_status": document_status(events, inv["url"]),
        "console_errors": await browser.get_console_errors(),
        "failed_requests": failed_requests(events),
        "a11y_violations": [],
    }
    if Capability.a11y_audit in browser.engine.capabilities:
        try:
            obs["a11y_violations"] = await browser.a11y_audit()
        except BrowserError as exc:
            log.warning("a11y audit failed on %s: %s", url, exc)
    return inv, obs


def page_counts(inv: dict, obs: dict) -> dict[str, int]:
    return {
        "links": len(inv["links"]),
        "forms": len(inv["forms"]),
        "buttons": len(inv["buttons"]),
        "inputs": len(inv["inputs"]) + sum(len(f.get("fields", [])) for f in inv["forms"]),
        "console_errors": len(obs["console_errors"]),
        "failed_requests": len(obs["failed_requests"]),
        "a11y_violations": len(obs["a11y_violations"]),
    }


MAX_PROBES_PER_PAGE = 20


async def probe_interactions(
    browser: BrowserSession, page_url: str, inv: dict, base_url: str, probed: set[str], authenticated: bool = False
) -> list[str]:
    """Pages only reachable by acting (a button that navigates, a login form) are invisible to link crawling.
    Click safe buttons, and with EXPLORE_SUBMIT_FORMS submit forms with sample data, and report where we land."""
    from app.executor.runner import (  # local: runner pulls in the AI and bug modules
        guard_location,
        settle,
    )
    from app.planner.rules import sample_value

    probes: list[tuple[str, dict]] = []
    careful = authenticated and not settings.auth_allow_actions  # a real account: only navigation controls
    if settings.explore_probe_buttons:
        probes += [
            ("click", b) for b in inv["buttons"]
            if not b.get("in_form") and b.get("visible") and b.get("text") and not b.get("disabled")
            and not any(w in b["text"].lower() for w in DESTRUCTIVE_WORDS) and (not careful or b.get("in_nav"))
        ]
    if settings.explore_submit_forms and not careful:
        probes += [("form", f) for f in inv["forms"] if f.get("submit")]
    landed: list[str] = []
    for kind, item in probes[:MAX_PROBES_PER_PAGE]:
        key = f"{kind}:{item['selector']}:{item.get('text') or item['submit']['text']}"
        if key in probed:
            continue  # the same header button on every page is probed once
        probed.add(key)
        try:
            await browser.navigate(page_url)
            await settle(browser)  # the thing to click may not be drawn yet
            if kind == "form":
                for fld in item["fields"]:
                    value = sample_value(fld)
                    if fld.get("visible") and value is not None:
                        await browser.fill(fld["selector"], value)
                await browser.click(item["submit"]["selector"])
            else:
                await browser.click(item["selector"])
            await settle(browser)
            await guard_location(browser, base_url)
            url = await browser.get_current_url()
        except BrowserError:
            continue
        if normalize_url(url) != normalize_url(page_url) and same_site(url, base_url) and should_follow(url, base_url):
            landed.append(url)
    return landed


@dataclass
class _Crawl:
    """What the signed-in and the anonymous pass of one exploration share."""

    ctx: JobContext
    project_id: int
    base_url: str
    contents: dict[str, str] = field(default_factory=dict)  # content hash -> url
    saved: set[str] = field(default_factory=set)  # normalized urls already inventoried
    probed: set[str] = field(default_factory=set)
    public: list[dict] = field(default_factory=list)  # inventories of anonymous pages (only these may reach the AI)
    signed: dict[str, str] = field(default_factory=dict)  # url -> content hash of pages saved by the signed-in pass
    found: int = 0
    unvisited: int = 0


async def _mark_public(exploration_id: int, normalized_url: str) -> None:
    async with SessionLocal() as db:
        page = await db.scalar(
            select(DiscoveredPage).where(DiscoveredPage.exploration_id == exploration_id, DiscoveredPage.normalized_url == normalized_url)
        )
        page.counts = {k: v for k, v in page.counts.items() if k != "authenticated"}
        await db.commit()


async def _crawl(c: _Crawl, browser: BrowserSession, login: login_session.Saved | None) -> None:
    """Breadth-first over every same-site page reachable from the start, signed in when `login` is given."""
    ctx, base_url = c.ctx, c.base_url
    secrets = login.secrets if login else []
    starts = [login.url, base_url] if login else [base_url]
    queue: deque[tuple[str, int]] = deque()
    seen: set[str] = set()
    for url in starts:
        if normalize_url(url) not in seen:
            seen.add(normalize_url(url))
            queue.append((url, 0))

    while queue and c.found < settings.max_pages:
        url, depth = queue.popleft()
        await ctx.log(
            f"Exploring {redact(url, secrets)} (depth {depth})" + (" signed in" if login else ""),
            progress=int(c.found / max(1, c.found + len(queue) + 1) * 95),
        )
        try:
            inv, obs = await inspect_page(browser, url)
            if login:
                # Signed in, yet sent to a sign-in form: make sure the session is still alive before going on.
                if normalize_url(inv["url"]) != normalize_url(url) and classify_page(inv) == "login":
                    await login_session.restore(browser, login)
                inv, obs = redact(inv, secrets), redact(obs, secrets)
        except BrowserError as exc:
            await ctx.log(redact(f"Could not load {url}: {exc}", secrets))
            continue

        final_url = inv["url"]
        if not same_site(final_url, base_url):
            await ctx.log(f"{url} redirected off-site to {final_url}; not inventoried")
            continue
        norm = normalize_url(final_url)
        if norm != normalize_url(url) and norm in seen:
            continue  # redirect to a page we already have
        seen.add(norm)
        key = content_key(inv)
        if (obs["http_status"] or 0) >= 400:
            key += final_url  # two different broken pages share one error template: still two pages
        if key in c.contents and norm not in c.saved:
            await ctx.log(f"{final_url} has the same content as {c.contents[key]}; skipped as duplicate")
            continue

        if not login and c.signed.get(norm) == key:
            # An anonymous visitor sees exactly the same page (the sign-in page, a help page): it is a public page.
            await _mark_public(ctx.job_id, norm)
            c.public.append(inv)
            del c.signed[norm]
        # The anonymous pass walks through pages the signed-in pass already has (to follow their links) without saving.
        if norm not in c.saved:
            c.contents[key] = final_url
            c.saved.add(norm)
            if login:
                c.signed[norm] = key
            else:
                c.public.append(inv)
            shot_path, shot_rel = new_path("explorations", str(ctx.job_id), f"page-{c.found + 1}.png")
            try:
                await browser.screenshot(str(shot_path))
            except BrowserError:
                shot_rel = None
            async with SessionLocal() as db:
                db.add(
                    DiscoveredPage(
                        project_id=c.project_id,
                        exploration_id=ctx.job_id,
                        url=final_url,
                        normalized_url=norm,
                        title=inv.get("title", "")[:500],
                        page_type=classify_page(inv),
                        depth=depth,
                        headings=inv["headings"],
                        links=inv["links"],
                        forms=inv["forms"],
                        buttons=inv["buttons"],
                        inputs=inv["inputs"],
                        navigation=inv.get("navs", []),
                        counts=page_counts(inv, obs) | ({"authenticated": 1} if login else {}),
                        screenshot_path=shot_rel,
                        **obs,
                    )
                )
                await db.commit()
            c.found += 1
            await ctx.update(pages_found=c.found)

        if depth < settings.max_depth:
            for link in inv["links"]:
                n = normalize_url(link["href"])
                if n not in seen and should_follow(link["href"], base_url):
                    seen.add(n)
                    queue.append((link["href"], depth + 1))
            for url_found in await probe_interactions(browser, final_url, inv, base_url, c.probed, login is not None):
                n = normalize_url(url_found)
                if n not in seen:
                    seen.add(n)
                    await ctx.log(redact(f"Found {url_found} by acting on {final_url}", secrets))
                    queue.append((url_found, depth + 1))
    c.unvisited += len(queue)


async def run_exploration(ctx: JobContext) -> None:
    async with SessionLocal() as db:
        exploration = await db.get(Exploration, ctx.job_id)
        project = await db.get(Project, exploration.project_id)
        crawl = _Crawl(ctx, project.id, project.base_url)
        project_uid = project.public_id

    try:
        target = await check_url(crawl.base_url)
    except UnsafeURLError as exc:
        raise RuntimeError(f"Target rejected: {exc}") from exc
    login = login_session.load(project_uid)

    await ctx.log(f"Launching {settings.browser_engine} session for {target.host}")
    async with open_session("explore", pin=target) as browser:
        await note_isolation(ctx, browser)
        if login:
            await login_session.restore(browser, login)
            await ctx.log("Using your saved login: exploring the pages behind the sign-in first")
            await _crawl(crawl, browser, login)
            await browser.reset_state()
            await ctx.log("Signed out: exploring what an anonymous visitor sees")
        await _crawl(crawl, browser, None)

        if settings.llm_enabled and crawl.public:
            from app.explorer.journeys import (
                record_journeys,  # local: journeys imports this module
            )

            await ctx.log("Recording multi-step journeys with the AI (public pages only)", progress=96)
            journeys = await record_journeys(ctx, browser, crawl.public, crawl.base_url)
            async with SessionLocal() as db:
                (await db.get(Exploration, ctx.job_id)).journeys = journeys
                await db.commit()
        await log_egress(ctx, browser)

    left = f"{crawl.unvisited} left unvisited (limit of {settings.max_pages} pages)" if crawl.unvisited else "nothing left to visit"
    await ctx.log(f"Exploration finished: {crawl.found} page(s) inventoried, {left}")


async def latest_pages(db, project_id: int) -> list[DiscoveredPage]:
    """Pages from the project's most recent exploration that found anything."""
    exp_id = await db.scalar(
        select(DiscoveredPage.exploration_id)
        .where(DiscoveredPage.project_id == project_id)
        .order_by(DiscoveredPage.exploration_id.desc())
        .limit(1)
    )
    if exp_id is None:
        return []
    return list(
        await db.scalars(select(DiscoveredPage).where(DiscoveredPage.exploration_id == exp_id).order_by(DiscoveredPage.id))
    )
