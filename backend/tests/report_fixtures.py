"""Hand-built runs for the exporter tests and for the examples in docs/api/examples/.

    uv run python -m tests.report_fixtures        # rewrites docs/api/examples/*.json and report.schema.json

Everything is fixed (ids, times), so the same input always gives the same bytes.
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.models import (
    Bug,
    BugCategory,
    BugStatus,
    ExecutionStatus,
    JobStatus,
    Priority,
    Project,
    TestCase,
    TestCategory,
    TestExecution,
    TestRun,
)

T0 = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
PROJECT = Project(id=1, public_id="3f0c2c1e-8a6e-4b7e-9a55-0c8f4d2b7a10", owner_id="u", name="Shop (staging)", base_url="https://staging.shop.example/")


def case(n: int, title: str, category=TestCategory.functional, priority=Priority.medium, url="https://staging.shop.example/") -> TestCase:
    return TestCase(id=n, project_id=1, key=f"TC-{n:03d}", title=title, category=category, priority=priority, start_url=url, steps=[])


def execution(n: int, title: str, status: ExecutionStatus = ExecutionStatus.passed, ms: int = 1200, **kw) -> TestExecution:
    steps = kw.pop("step_results", [{"index": 0, "action": "navigate", "description": "Open the page", "status": "passed", "detail": "ok"}])
    return TestExecution(
        id=n, run_id=1, test_case_id=n, test_key=f"TC-{n:03d}", test_title=title, status=status, step_results=steps,
        attempts=kw.pop("attempts", []), reproducibility=kw.pop("reproducibility", None), failed_step=kw.pop("failed_step", None),
        error_message=kw.pop("error_message", None), final_url=kw.pop("final_url", "https://staging.shop.example/"),
        console_errors=kw.pop("console_errors", []), network_failures=kw.pop("network_failures", []),
        screenshot_path=kw.pop("screenshot_path", f"runs/1/TC-{n:03d}.png"), bug_id=kw.pop("bug_id", None), duration_ms=ms, **kw,
    )


def bug(n: int, title: str, classification: str, confidence: float | None, severity=Priority.high, test_key="TC-002", status=BugStatus.open) -> Bug:
    return Bug(
        id=n, project_id=1, run_id=1, test_key=test_key, fingerprint=f"fp{n}", title=title, description="The checkout button does nothing.",
        category=BugCategory.functional, severity=severity, status=status, affected_url="https://staging.shop.example/cart",
        reproduction_steps=["Open https://staging.shop.example/cart", "Click 'Checkout'", "Nothing happens"], console_logs=["TypeError: x is undefined"],
        network_logs=[{"url": "https://staging.shop.example/api/checkout", "status": 500}], screenshot_path=f"runs/1/{test_key}.png",
        classification=classification, confidence=confidence, occurrences=1, first_seen=T0, last_seen=T0 + timedelta(seconds=30),
    )


def run(executions: list[TestExecution], *, status=JobStatus.completed, total: int | None = None, error: str | None = None) -> TestRun:
    c = lambda s: sum(1 for e in executions if e.status == s)
    r = TestRun(
        id=1, project_id=1, status=status, total=len(executions) if total is None else total, passed=c("passed"), failed=c("failed"),
        errored=c("error"), needs_review=c("needs_review"), flaky=c("flaky"), error=error, started_at=T0, finished_at=T0 + timedelta(seconds=42),
        log=[], current_test="", current_url="", os_isolated=True,
    )
    r.executions = executions
    return r


def cases(executions: list[TestExecution]) -> dict[int, TestCase]:
    return {e.test_case_id: case(e.test_case_id, e.test_title) for e in executions}


def passed() -> tuple[TestRun, dict, list]:
    ex = [execution(1, "Home page loads"), execution(2, "Contact form accepts valid input", ms=2100), execution(3, "No horizontal overflow on mobile", ms=800)]
    return run(ex), cases(ex), []


def failed() -> tuple[TestRun, dict, list]:
    attempts = [{"status": "failed", "failed_step": 2, "error": "Clicking 'Checkout' changed nothing", "duration_ms": 1500}] * 3
    ex = [
        execution(1, "Home page loads"),
        execution(2, "Checkout button works", ExecutionStatus.failed, ms=4600, failed_step=2, error_message="Clicking 'Checkout' changed nothing",
                  attempts=attempts, reproducibility="reproducible", bug_id=1,
                  step_results=[{"index": 0, "action": "navigate", "description": "Open the cart", "status": "passed", "detail": "ok"},
                                {"index": 1, "action": "click", "description": "Click Checkout", "status": "passed", "detail": "clicked"},
                                {"index": 2, "action": "assert_effect", "description": "Something changed", "status": "failed", "detail": "Clicking 'Checkout' changed nothing"}]),
        execution(3, "Search returns results"),
    ]
    return run(ex), cases(ex), [bug(1, "Checkout button does nothing", "confirmed", 0.95)]


def flaky() -> tuple[TestRun, dict, list]:
    attempts = [{"status": "failed", "failed_step": 1, "error": "Console error: flaky boom", "duration_ms": 900},
                {"status": "passed", "failed_step": None, "error": None, "duration_ms": 850}]
    ex = [
        execution(1, "Home page loads"),
        execution(2, "Promo banner renders", ExecutionStatus.flaky, ms=1800, failed_step=1, error_message="Console error: flaky boom",
                  attempts=attempts, reproducibility="intermittent", bug_id=1, console_errors=["Uncaught Error: flaky boom"]),
    ]
    return run(ex), cases(ex), [bug(1, "Promo banner throws intermittently", "flaky", 0.3, severity=Priority.medium, test_key="TC-002")]


def infrastructure_error() -> tuple[TestRun, dict, list]:
    msg = "Could not prepare or open https://staging.shop.example/: Browser command timed out after 45s"
    attempts = [{"status": "error", "failed_step": None, "error": msg, "duration_ms": 45000}] * 3
    ex = [execution(n, t, ExecutionStatus.error, ms=135000, error_message=msg, attempts=attempts, reproducibility="infrastructure", screenshot_path=None)
          for n, t in ((1, "Home page loads"), (2, "Checkout button works"))]
    return run(ex), cases(ex), []


SCENARIOS = {"passed": passed, "failed": failed, "flaky": flaky, "infrastructure_error": infrastructure_error}


if __name__ == "__main__":
    import os

    os.environ.setdefault("INTERNAL_AUTH_SECRET", "x")
    from app.reports.export import build_report, schema_json, to_json

    out = Path(__file__).resolve().parents[2] / "docs" / "api"
    (out / "examples").mkdir(parents=True, exist_ok=True)
    for name, make in SCENARIOS.items():
        r, tests, bugs = make()
        (out / "examples" / f"{name}.json").write_text(to_json(build_report(r, PROJECT, tests, bugs)))
    (out / "report.schema.json").write_text(schema_json())
    print("wrote", out, file=sys.stderr)
