"""Test execution engine: runs test cases in one isolated browser session per run."""

import asyncio
import logging
import time
from dataclasses import dataclass, field

from sqlalchemy import select

from app.ai.analysis import analyze_bug
from app.ai.llm import LLMError
from app.browser import open_session
from app.browser.base import BrowserError, BrowserSession, Capability
from app.bugs.detector import record_bug
from app.config import settings
from app.db import SessionLocal
from app.executor.assertions import check, failed_same_site
from app.jobs import JobContext
from app.models import Bug, ExecutionStatus, Project, TestCase, TestExecution, TestRun
from app.schemas import TestStep
from app.security.url_guard import UnsafeURLError, check_url, same_site
from app.storage import new_path

log = logging.getLogger(__name__)
DESKTOP = (1280, 800)
NAVIGATING_ACTIONS = {"navigate", "click", "press"}


@dataclass
class ExecutionResult:
    status: ExecutionStatus
    step_results: list[dict] = field(default_factory=list)
    failed_step: int | None = None
    error_message: str | None = None
    final_url: str = ""
    console_errors: list[str] = field(default_factory=list)
    network_failures: list[dict] = field(default_factory=list)
    screenshot_path: str | None = None
    duration_ms: int = 0


async def settle(browser: BrowserSession, timeout: float = 10) -> None:
    """Wait for a navigation the last action may have started to finish loading."""
    await asyncio.sleep(0.3)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if await browser.evaluate("document.readyState") == "complete":
                return
        except BrowserError:
            pass  # document swapped mid-check; try again
        await asyncio.sleep(0.25)


async def guard_location(browser: BrowserSession, base_url: str) -> None:
    """After any navigation: an off-site destination must still be a public address."""
    url = await browser.get_current_url()
    if url.startswith(("about:", "chrome-error:", "data:")) or same_site(url, base_url):
        return
    try:
        await check_url(url)
    except UnsafeURLError as exc:
        await browser.navigate("about:blank")
        raise BrowserError(f"Navigation blocked by URL policy: {exc}") from exc


async def run_action(step: TestStep, browser: BrowserSession, base_url: str) -> str:
    a = step.action
    if a == "navigate":
        if not same_site(step.url, base_url):  # type: ignore[arg-type]
            raise BrowserError(f"Refusing to navigate off-site to {step.url}")
        await browser.navigate(step.url)  # type: ignore[arg-type]
    elif a == "click":
        await browser.click(step.selector)  # type: ignore[arg-type]
    elif a == "fill":
        await browser.fill(step.selector, step.value or "")  # type: ignore[arg-type]
    elif a == "press":
        await browser.press(step.key)  # type: ignore[arg-type]
    elif a == "wait_for_text":
        await browser.wait_for_text(step.text)  # type: ignore[arg-type]
    elif a == "set_viewport":
        await browser.set_viewport(step.width, step.height)  # type: ignore[arg-type]
    else:
        raise BrowserError(f"Unknown action {a}")
    if a in NAVIGATING_ACTIONS:
        await settle(browser)
        await guard_location(browser, base_url)
    return "done"


async def execute_test(browser: BrowserSession, test: TestCase, base_url: str, evidence_key: str) -> ExecutionResult:
    started = time.monotonic()
    result = ExecutionResult(status=ExecutionStatus.passed)
    missing = [c for c in test.required_capabilities if Capability(c) not in browser.engine.capabilities]
    if missing:
        result.status = ExecutionStatus.skipped
        result.error_message = f"Engine '{browser.engine.name}' lacks: {', '.join(missing)}"
        return result

    try:
        if Capability.viewport in browser.engine.capabilities:
            await browser.set_viewport(*DESKTOP)
        await browser.clear_observations()
        await browser.navigate(test.start_url)
        await settle(browser)
        await guard_location(browser, base_url)
        for i, raw in enumerate(test.steps):
            step = TestStep.model_validate(raw)  # re-validate: rows may predate a schema change
            entry = {"index": i, "action": step.action, "description": step.description}
            try:
                if step.is_assertion:
                    passed, detail = await check(step, browser, base_url)
                    entry |= {"status": "passed" if passed else "failed", "detail": detail}
                else:
                    entry |= {"status": "passed", "detail": await run_action(step, browser, base_url)}
            except BrowserError as exc:
                entry |= {"status": "error", "detail": str(exc)}
            result.step_results.append(entry)
            if entry["status"] != "passed":
                result.failed_step = i
                result.status = ExecutionStatus.failed if entry["status"] == "failed" else ExecutionStatus.error
                result.error_message = entry["detail"]
                break
    except BrowserError as exc:
        result.status = ExecutionStatus.error
        result.error_message = f"Could not open {test.start_url}: {exc}"

    # Evidence, whatever happened above. Each piece is best-effort and independent.
    try:
        result.final_url = await browser.get_current_url()
        result.console_errors = await browser.get_console_errors()
        result.network_failures = failed_same_site(await browser.get_network_events(), base_url)
    except BrowserError as exc:
        log.warning("evidence collection failed for %s: %s", test.key, exc)
    if Capability.screenshot in browser.engine.capabilities:
        path, rel = new_path(evidence_key, f"{test.key}.png")
        try:
            await browser.screenshot(str(path))
            result.screenshot_path = rel
        except BrowserError as exc:
            log.warning("screenshot failed for %s: %s", test.key, exc)
    result.duration_ms = int((time.monotonic() - started) * 1000)
    return result


async def run_tests(ctx: JobContext) -> None:
    async with SessionLocal() as db:
        run = await db.get(TestRun, ctx.job_id)
        project = await db.get(Project, run.project_id)
        base_url, project_id = project.base_url, project.id
        query = select(TestCase).where(TestCase.project_id == project_id).order_by(TestCase.id)
        if run.test_case_ids is not None:
            query = query.where(TestCase.id.in_(run.test_case_ids))
        else:
            query = query.where(TestCase.enabled.is_(True))
        tests = list(await db.scalars(query))

    if not tests:
        raise RuntimeError("No enabled test cases to run. Generate tests first.")
    try:
        target = await check_url(base_url)
    except UnsafeURLError as exc:
        raise RuntimeError(f"Target rejected: {exc}") from exc

    caps = frozenset(Capability(c) for t in tests for c in t.required_capabilities)
    await ctx.update(total=len(tests))
    counts = {"passed": 0, "failed": 0, "errored": 0}
    new_bug_ids: list[int] = []

    async with open_session("execute", pin=target, extra=caps) as browser:
        await ctx.log(f"Browser session started ({browser.engine.name}); running {len(tests)} test(s)")
        for n, test in enumerate(tests, 1):
            await ctx.log(f"{test.key}: {test.title}", current_test=f"{test.key} {test.title}"[:300])
            res = await execute_test(browser, test, base_url, f"runs/{ctx.job_id}")
            async with SessionLocal() as db:
                execution = TestExecution(
                    run_id=ctx.job_id,
                    test_case_id=test.id,
                    test_key=test.key,
                    test_title=test.title,
                    status=res.status,
                    step_results=res.step_results,
                    failed_step=res.failed_step,
                    error_message=res.error_message,
                    final_url=res.final_url,
                    console_errors=res.console_errors[:50],
                    network_failures=res.network_failures[:50],
                    screenshot_path=res.screenshot_path,
                    duration_ms=res.duration_ms,
                )
                db.add(execution)
                tc = await db.get(TestCase, test.id)
                tc.last_status = res.status
                await db.flush()
                if res.status == ExecutionStatus.failed:
                    bug, is_new = await record_bug(db, project_id, ctx.job_id, execution, tc)
                    execution.bug_id = bug.id
                    if is_new:
                        new_bug_ids.append(bug.id)
                await db.commit()
            key = {"passed": "passed", "failed": "failed", "error": "errored"}.get(res.status)
            if key:
                counts[key] += 1
            verdict = res.status.upper() + (f" - {res.error_message[:200]}" if res.error_message else "")
            await ctx.log(
                f"{test.key} {verdict}",
                progress=int(n / len(tests) * (90 if settings.llm_enabled else 100)),
                current_url=res.final_url[:2048],
                last_screenshot=res.screenshot_path,
                **counts,
            )

    if new_bug_ids and settings.llm_enabled:
        await analyze_new_bugs(ctx, new_bug_ids)


async def analyze_new_bugs(ctx: JobContext, bug_ids: list[int]) -> None:
    await ctx.log(f"AI analysis of {len(bug_ids)} new bug(s)")
    for bug_id in bug_ids[:20]:
        async with SessionLocal() as db:
            bug = await db.get(Bug, bug_id)
            expected = ""
            if bug.test_key:
                expected = await db.scalar(
                    select(TestCase.expected_result).where(
                        TestCase.project_id == bug.project_id, TestCase.key == bug.test_key
                    )
                ) or ""
            try:
                bug.ai_analysis = await analyze_bug(bug, expected)
                await db.commit()
            except LLMError as exc:
                await ctx.log(f"AI analysis skipped: {exc}")
                return
