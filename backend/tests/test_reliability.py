"""Flake control and isolation. Unit tests for the verdict logic; integration tests drive a real browser."""

import shutil

import httpx
import pytest

import app.models  # noqa: F401  registers the tables db_ready creates
from app.executor.reliability import (
    bug_classification,
    classify_attempts,
    confidence,
    run_verdict,
    stronger,
)


def A(status, step=None):
    return {"status": status, "failed_step": step}


def test_reproducibility_from_attempts():
    assert classify_attempts([A("passed")]) is None
    assert classify_attempts([A("failed", 1)]) is None  # never re-run: nothing to judge
    assert classify_attempts([A("failed", 1), A("failed", 1), A("failed", 1)]) == "reproducible"
    assert classify_attempts([A("failed", 1), A("passed")]) == "intermittent"
    assert classify_attempts([A("failed", 1), A("failed", 1), A("passed")]) == "intermittent"
    assert classify_attempts([A("failed", 1), A("failed", 2)]) == "inconclusive"  # different step
    assert classify_attempts([A("failed", 1), A("error", 1)]) == "inconclusive"
    assert classify_attempts([A("error", 0), A("error", 0), A("error", 0)]) == "infrastructure"
    assert classify_attempts([A("error", 0), A("passed")]) == "intermittent"


def test_only_a_reproduced_failure_is_confirmed():
    assert bug_classification("reproducible") == "confirmed"
    assert bug_classification("intermittent") == "flaky"
    for other in (None, "inconclusive", "infrastructure"):
        assert bug_classification(other) == "suspected"  # retries off or unclear: never "confirmed"


def test_confidence_is_deterministic_and_ordered():
    assert confidence("reproducible", 3) == 0.95
    assert confidence("reproducible", 2) == 0.85
    assert confidence(None, 1) == 0.5
    assert confidence("intermittent", 2) < confidence("inconclusive", 3) < confidence(None, 1) < confidence("reproducible", 2)


def test_re_detection_can_raise_a_classification_never_lower_it():
    assert stronger("flaky", "confirmed") and stronger("suspected", "confirmed") and stronger("flaky", "suspected")
    assert not stronger("confirmed", "flaky") and not stronger("confirmed", "confirmed")
    assert not stronger("needs_clarification", "confirmed")  # questions change only when the owner answers


@pytest.mark.parametrize(
    ("status", "passed", "failed", "errored", "verdict"),
    [
        ("completed", 5, 0, 0, "passed"),
        ("completed", 5, 2, 0, "partially_failed"),
        ("completed", 0, 3, 0, "failed"),
        ("completed", 0, 0, 4, "infrastructure_error"),  # every test hit an automation error: not the site's fault
        ("completed", 5, 0, 1, "passed"),  # an isolated automation error does not fail the run
        ("failed", 3, 0, 0, "infrastructure_error"),  # the job crashed
        ("timed_out", 3, 0, 0, "timed_out"),
        ("cancelled", 1, 0, 0, "cancelled"),
        ("running", 0, 0, 0, "running"),
    ],
)
def test_run_verdict(status, passed, failed, errored, verdict):
    assert run_verdict(status, passed, failed, errored) == verdict


# ---------- integration: real browser against the fixture server ----------

browser_needed = pytest.mark.skipif(shutil.which("agent-browser") is None, reason="agent-browser CLI not installed")


async def run_cases(base: str, cases: list[tuple[str, str, list[dict]]]):
    """Insert tests directly and run them with the real executor. Returns (run, executions by key, bugs)."""
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.executor.runner import run_tests
    from app.jobs import JobContext
    from app.models import Bug, Project, TestCase, TestCategory, TestExecution, TestRun

    async with SessionLocal() as db:
        project = Project(owner_id="u", name="reliability", base_url=base + "/")
        db.add(project)
        await db.flush()
        for n, (path, title, steps) in enumerate(cases, 1):
            db.add(TestCase(project_id=project.id, key=f"TC-{n:03d}", title=title, category=TestCategory.functional,
                            start_url=base + path, steps=steps, required_capabilities=["navigate", "interact", "evaluate"]))
        run = TestRun(project_id=project.id, log=[])
        db.add(run)
        await db.commit()
        run_id, project_id = run.id, project.id
    await run_tests(JobContext(TestRun, run_id))
    async with SessionLocal() as db:
        run = await db.get(TestRun, run_id)
        execs = {e.test_key: e for e in await db.scalars(select(TestExecution).where(TestExecution.run_id == run_id))}
        bugs = list(await db.scalars(select(Bug).where(Bug.project_id == project_id)))
        return run, execs, bugs


NO_ERRORS = [{"action": "assert_no_console_errors", "description": "No JavaScript errors"}]


@browser_needed
@pytest.mark.anyio
async def test_a_failure_that_vanishes_on_rerun_is_flaky_not_a_pass_and_not_confirmed(db_ready, fixture_site):
    async with httpx.AsyncClient() as c:
        await c.get(fixture_site + "/__reset")
    run, execs, bugs = await run_cases(fixture_site, [("/flaky-once.html", "Flaky page", NO_ERRORS)])
    e = execs["TC-001"]
    assert e.status == "flaky"  # never silently "passed"
    assert e.reproducibility == "intermittent"
    assert [a["status"] for a in e.attempts] == ["failed", "passed"]
    assert e.error_message and "flaky boom" in " ".join(e.console_errors + [e.error_message])  # the failing attempt's evidence is kept
    assert e.screenshot_path and "retry" not in e.screenshot_path  # first (failing) screenshot not overwritten
    assert (run.passed, run.failed, run.flaky) == (0, 0, 1)
    assert [(b.classification, b.confidence) for b in bugs] == [("flaky", 0.3)]


@browser_needed
@pytest.mark.anyio
async def test_a_failure_that_reproduces_is_confirmed_with_every_attempt_recorded(db_ready, fixture_site):
    run, execs, bugs = await run_cases(fixture_site, [("/always-broken.html", "Broken page", NO_ERRORS)])
    e = execs["TC-001"]
    assert (e.status, e.reproducibility) == ("failed", "reproducible")
    assert [a["status"] for a in e.attempts] == ["failed", "failed", "failed"]
    assert [(b.classification, b.confidence) for b in bugs] == [("confirmed", 0.95)]
    assert (run.failed, run.flaky) == (1, 0)


@browser_needed
@pytest.mark.anyio
async def test_one_tests_cookies_and_storage_do_not_leak_into_the_next(db_ready, fixture_site):
    seen = [{"action": "assert_text_visible", "text": "cookie=absent cart=absent", "description": "Starts logged out with an empty cart"}]
    _, execs, _ = await run_cases(
        fixture_site, [("/set-state.html", "Writes a cookie and a cart", NO_ERRORS), ("/whoami.html", "Starts clean", seen)]
    )
    assert execs["TC-001"].status == "passed"
    assert execs["TC-002"].status == "passed", execs["TC-002"].error_message
