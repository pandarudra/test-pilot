"""Test execution engine: runs test cases in one isolated browser session per run."""

import asyncio
import logging
import time
from dataclasses import dataclass, field

from sqlalchemy import select

from app import login_session
from app.ai.analysis import analyze_bug, propose_behavior
from app.ai.llm import LLMError
from app.browser import log_egress, note_isolation, open_session
from app.browser.base import BrowserError, BrowserSession, Capability
from app.bugs.detector import record_bug
from app.config import settings
from app.db import SessionLocal
from app.executor.assertions import capture_state, check, failed_same_site
from app.executor.reliability import INFRASTRUCTURE, INTERMITTENT, classify_attempts
from app.jobs import JobContext
from app.login_session import AUTH_PRECONDITION, redact
from app.models import (
    Bug,
    BugStatus,
    ExecutionStatus,
    Project,
    TestCase,
    TestExecution,
    TestRun,
)
from app.schemas import TestStep
from app.security.url_guard import UnsafeURLError, check_url, normalize_url, same_site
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
    review_step: int | None = None
    review_steps: list[int] = field(default_factory=list)
    screenshot_path: str | None = None
    duration_ms: int = 0
    attempts: list[dict] = field(default_factory=list)  # one entry per attempt; this result is the first one
    reproducibility: str | None = None


# [loaded, something to use, size of the page]
_PAGE_SHAPE_JS = (
    "[document.readyState === 'complete', !!document.querySelector('a[href],button,input,select,textarea,[role=button]'), "
    "document.getElementsByTagName('*').length + ':' + (document.body ? document.body.innerText.length : 0)].join('|')"
)


async def settle(browser: BrowserSession, timeout: float = 15) -> None:
    """Wait until the page is loaded and drawn. A single-page app fires `load` on an empty shell or a spinner, so also
    wait for something to use (a link, button or field) and for the page to stop changing.

    ponytail: DOM heuristic. A page with nothing to use costs the whole timeout, and a skeleton that sits still with a
    menu around it passes early; watching in-flight requests is the upgrade.
    """
    await asyncio.sleep(0.3)
    deadline = time.monotonic() + timeout
    last, same = None, 0
    while time.monotonic() < deadline:
        try:
            shape = await browser.evaluate(_PAGE_SHAPE_JS)
            same = same + 1 if shape == last else 0
            last = shape
            if str(shape).startswith("true|true|") and same >= 3:
                return
        except BrowserError:
            last, same = None, 0  # document swapped mid-check; try again
        await asyncio.sleep(0.25)


async def fresh_state(browser: BrowserSession, url: str) -> None:
    """Empty local/session storage, then reload, so a multi-step flow does not inherit another test's state."""
    try:
        await browser.evaluate("(() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} return 1; })()")
        await browser.navigate(url)
        await settle(browser)
    except BrowserError:
        pass  # storage can be blocked on some origins; the flow still runs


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


async def execute_test(
    browser: BrowserSession, test: TestCase, base_url: str, evidence_key: str, attempt: int = 0,
    login: login_session.Saved | None = None,
) -> ExecutionResult:
    started = time.monotonic()
    result = ExecutionResult(status=ExecutionStatus.passed)
    missing = [c for c in test.required_capabilities if Capability(c) not in browser.engine.capabilities]
    if missing:
        result.status = ExecutionStatus.skipped
        result.error_message = f"Engine '{browser.engine.name}' lacks: {', '.join(missing)}"
        return result
    signed_in = AUTH_PRECONDITION in (test.preconditions or [])
    if signed_in and login is None:
        result.status = ExecutionStatus.skipped
        result.error_message = "Needs a saved login: sign in from the project's Login tab, then run again"
        return result

    try:
        if Capability.viewport in browser.engine.capabilities:
            await browser.set_viewport(*DESKTOP)
        await browser.clear_observations()
        await browser.reset_state()  # no cookies or storage from the previous test (or the previous attempt)
        if signed_in:
            await browser.load_state(login.state)  # type: ignore[union-attr, attr-defined]
        await browser.navigate(test.start_url)
        await settle(browser)
        if signed_in and normalize_url(await browser.get_current_url()) != normalize_url(test.start_url) \
                and await login_session.shows_login_form(browser):
            raise BrowserError("The saved login no longer works: the site asked to sign in again")
        if test.source == "journey":
            await fresh_state(browser, test.start_url)  # a recorded flow starts from an empty cart, not the last test's
        await guard_location(browser, base_url)
        baseline: dict | None = None
        for i, raw in enumerate(test.steps):
            step = TestStep.model_validate(raw)  # re-validate: rows may predate a schema change
            entry = {"index": i, "action": step.action, "description": step.description}
            try:
                if step.action == "observe":
                    baseline = await capture_state(browser)
                    entry |= {"status": "passed", "detail": "State recorded"}
                elif step.is_assertion:
                    passed, detail = await check(step, browser, base_url, baseline)
                    # Outcomes the engine cannot call a defect on its own: ask the owner instead of filing a bug.
                    undecidable = step.action == "assert_effect" or step.soft
                    entry |= {"status": "passed" if passed else "review" if undecidable else "failed", "detail": detail}
                else:
                    entry |= {"status": "passed", "detail": await run_action(step, browser, base_url)}
            except BrowserError as exc:
                entry |= {"status": "error", "detail": str(exc)}
            result.step_results.append(entry)
            if entry["status"] == "review":
                result.review_steps.append(i)
                if result.review_step is None:
                    result.review_step, result.error_message = i, entry["detail"]
                continue  # keep going: later steps may still prove a real defect
            if entry["status"] != "passed":
                result.failed_step = i
                result.status = ExecutionStatus.failed if entry["status"] == "failed" else ExecutionStatus.error
                result.error_message = entry["detail"]
                break
        if result.status == ExecutionStatus.passed and result.review_step is not None:
            result.status = ExecutionStatus.review
            result.failed_step = result.review_step
    except BrowserError as exc:
        result.status = ExecutionStatus.error
        result.error_message = f"Could not prepare or open {test.start_url}: {exc}"

    # Evidence, whatever happened above. Each piece is best-effort and independent.
    try:
        result.final_url = await browser.get_current_url()
        result.console_errors = await browser.get_console_errors()
        result.network_failures = failed_same_site(await browser.get_network_events(), base_url)
    except BrowserError as exc:
        log.warning("evidence collection failed for %s: %s", test.key, exc)
    if Capability.screenshot in browser.engine.capabilities:
        # A re-run never overwrites the screenshot of the failure it is checking.
        path, rel = new_path(evidence_key, f"{test.key}.png" if attempt == 0 else f"{test.key}-retry{attempt}.png")
        try:
            await browser.screenshot(str(path))
            result.screenshot_path = rel
        except BrowserError as exc:
            log.warning("screenshot failed for %s: %s", test.key, exc)
    if signed_in:
        secrets = login.secrets  # type: ignore[union-attr]
        for name in ("step_results", "error_message", "final_url", "console_errors", "network_failures"):
            setattr(result, name, redact(getattr(result, name), secrets))
    result.duration_ms = int((time.monotonic() - started) * 1000)
    return result


def _attempt(res: ExecutionResult) -> dict:
    return {"status": res.status.value, "failed_step": res.failed_step, "error": res.error_message, "duration_ms": res.duration_ms}


async def execute_verified(
    browser: BrowserSession, test: TestCase, base_url: str, evidence_key: str, login: login_session.Saved | None = None
) -> ExecutionResult:
    """Run a test; if it fails or errors, re-run it from a clean state (until one attempt passes, at most
    FLAKE_RETRIES times) so a failure is only called reproducible when it reproduced.

    The returned result is always the *first* attempt, with its own evidence. A later pass never erases it: it
    changes the status to `flaky` instead, and every attempt stays in `attempts`."""
    first = await execute_test(browser, test, base_url, evidence_key, login=login)
    first.attempts = [_attempt(first)]
    if first.status not in (ExecutionStatus.failed, ExecutionStatus.error):
        return first
    for n in range(1, settings.flake_retries + 1):
        again = await execute_test(browser, test, base_url, evidence_key, attempt=n, login=login)
        first.attempts.append(_attempt(again))
        if again.status == ExecutionStatus.passed:
            break
    first.reproducibility = classify_attempts(first.attempts)
    if first.reproducibility == INTERMITTENT:
        first.status = ExecutionStatus.flaky
    elif first.reproducibility == INFRASTRUCTURE:
        first.status = ExecutionStatus.error
    return first


async def run_tests(ctx: JobContext) -> None:
    async with SessionLocal() as db:
        run = await db.get(TestRun, ctx.job_id)
        project = await db.get(Project, run.project_id)
        base_url, project_id, project_uid = project.base_url, project.id, project.public_id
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

    behind_login = {t.id for t in tests if AUTH_PRECONDITION in (t.preconditions or [])}
    login = login_session.load(project_uid) if behind_login else None

    caps = frozenset(Capability(c) for t in tests for c in t.required_capabilities)
    await ctx.update(total=len(tests))
    counts = {"passed": 0, "failed": 0, "errored": 0, "needs_review": 0, "flaky": 0}
    new_bug_ids: list[int] = []

    async with open_session("execute", pin=target, extra=caps) as browser:
        await ctx.log(f"Browser session started ({browser.engine.name}); running {len(tests)} test(s)")
        await ctx.update(os_isolated=await note_isolation(ctx, browser))
        if login:
            await login_session.restore(browser, login)  # fails the run early and clearly if the session has expired
            await ctx.log(f"Saved login works; {len(behind_login)} test(s) run signed in")
        for n, test in enumerate(tests, 1):
            await ctx.log(f"{test.key}: {test.title}", current_test=f"{test.key} {test.title}"[:300])
            res = await execute_verified(browser, test, base_url, f"runs/{ctx.job_id}", login)
            async with SessionLocal() as db:
                execution = TestExecution(
                    run_id=ctx.job_id,
                    test_case_id=test.id,
                    test_key=test.key,
                    test_title=test.title,
                    status=res.status,
                    step_results=res.step_results,
                    attempts=res.attempts,
                    reproducibility=res.reproducibility,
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
                await db.flush()
                questions = [await record_bug(db, project_id, ctx.job_id, execution, tc, i) for i in res.review_steps]
                failed_bug = None
                # A flaky test is filed (as flaky) only when its first attempt was a real assertion failure, not an automation error.
                if res.status == ExecutionStatus.failed or (
                    res.status == ExecutionStatus.flaky and res.attempts[0]["status"] == "failed"
                ):
                    failed_bug = await record_bug(db, project_id, ctx.job_id, execution, tc)
                    questions = [q for q in questions if q[0].id != failed_bug[0].id]
                linked = failed_bug or (questions[0] if questions else None)
                if linked:
                    execution.bug_id = linked[0].id
                if test.id not in behind_login:  # what is behind a login is never sent to the AI on our own initiative
                    new_bug_ids += [b.id for b, is_new in [*questions, *([failed_bug] if failed_bug else [])] if is_new]
                if res.status == ExecutionStatus.review:
                    # The owner already answered these questions: all "works as intended" passes; any stated expectation fails.
                    states = [b.status for b, _ in questions]
                    if all(st == BugStatus.ignored for st in states):
                        res.status = execution.status = ExecutionStatus.passed
                    elif BugStatus.open in states:
                        res.status = execution.status = ExecutionStatus.failed
                tc.last_status = res.status
                await db.commit()
            key = {"passed": "passed", "failed": "failed", "error": "errored", "needs_review": "needs_review", "flaky": "flaky"}.get(res.status)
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
        await log_egress(ctx, browser)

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
                if bug.status == BugStatus.needs_review:
                    bug.ai_analysis = await propose_behavior(bug)
                    bug.proposal = bug.ai_analysis.get("summary") or bug.proposal
                else:
                    bug.ai_analysis = await analyze_bug(bug, expected)
                await db.commit()
            except LLMError as exc:
                await ctx.log(f"AI analysis skipped: {exc}")
                return
