"""Bounded website explorer: BFS over same-site pages, one isolated browser session."""

import hashlib
import json
import logging
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select

from app.browser import open_session
from app.browser.base import BrowserError, BrowserSession, Capability
from app.config import settings
from app.db import SessionLocal
from app.jobs import JobContext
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
DESTRUCTIVE_WORDS = ("logout", "log-out", "signout", "sign-out", "delete", "remove", "unsubscribe", "destroy")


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
    await browser.clear_observations()
    await browser.navigate(url)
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


async def run_exploration(ctx: JobContext) -> None:
    async with SessionLocal() as db:
        exploration = await db.get(Exploration, ctx.job_id)
        project = await db.get(Project, exploration.project_id)
        base_url, project_id = project.base_url, project.id

    try:
        target = await check_url(base_url)
    except UnsafeURLError as exc:
        raise RuntimeError(f"Target rejected: {exc}") from exc

    await ctx.log(f"Launching {settings.browser_engine} session for {target.host}")
    queue: deque[tuple[str, int]] = deque([(base_url, 0)])
    seen: set[str] = {normalize_url(base_url)}
    contents: dict[str, str] = {}
    found = 0

    async with open_session("explore", pin=target) as browser:
        while queue and found < settings.max_pages:
            url, depth = queue.popleft()
            await ctx.log(f"Exploring {url} (depth {depth})", progress=int(found / settings.max_pages * 95))
            try:
                inv, obs = await inspect_page(browser, url)
            except BrowserError as exc:
                await ctx.log(f"Could not load {url}: {exc}")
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
            if key in contents:
                await ctx.log(f"{final_url} has the same content as {contents[key]}; skipped as duplicate")
                continue
            contents[key] = final_url

            shot_path, shot_rel = new_path("explorations", str(ctx.job_id), f"page-{found + 1}.png")
            try:
                await browser.screenshot(str(shot_path))
            except BrowserError:
                shot_rel = None

            async with SessionLocal() as db:
                db.add(
                    DiscoveredPage(
                        project_id=project_id,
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
                        counts=page_counts(inv, obs),
                        screenshot_path=shot_rel,
                        **obs,
                    )
                )
                await db.commit()
            found += 1
            await ctx.update(pages_found=found)

            if depth < settings.max_depth:
                for link in inv["links"]:
                    n = normalize_url(link["href"])
                    if n not in seen and should_follow(link["href"], base_url):
                        seen.add(n)
                        queue.append((link["href"], depth + 1))

    await ctx.log(f"Exploration finished: {found} page(s) inventoried, {len(queue)} left unvisited (limits)")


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
