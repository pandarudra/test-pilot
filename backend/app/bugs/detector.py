"""Turns failed assertions into classified, de-duplicated bug reports.

Only failed assertions become bugs. Executions that ended in `error` (automation or
infrastructure trouble) never do: they are reported on the run instead.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Bug,
    BugCategory,
    BugStatus,
    Priority,
    TestCase,
    TestCategory,
    TestExecution,
)

_SEVERITY_ORDER = [Priority.low, Priority.medium, Priority.high, Priority.critical]


@dataclass
class BugDraft:
    title: str
    category: BugCategory
    severity: Priority
    signature: str  # what makes two failures "the same underlying issue"
    description: str
    affected_url: str
    failed_step: str
    reproduction_steps: list[str] = field(default_factory=list)


def _path(url: str) -> str:
    p = urlsplit(url)
    return f"{p.netloc}{p.path or '/'}"


def _strip_volatile(text: str) -> str:
    """Remove line/column numbers and hex ids so the same error from different loads matches."""
    return re.sub(r":\d+:\d+|0x[0-9a-f]+|\b\d{4,}\b", "", text)[:300]


def classify(step: dict, detail: str, test: TestCase, url: str, console: list[str], network: list[dict]) -> BugDraft:
    a = step["action"]
    page = _path(url)
    common = {"affected_url": url, "failed_step": f"{step['action']}: {step.get('description') or ''}".strip(": ")}

    if a == "assert_http_ok":
        status = re.search(r"status (\d{3})", detail)
        code = status.group(1) if status else "error"
        nav = test.category == TestCategory.navigation or code == "404"
        return BugDraft(
            title=f"{'Broken link' if nav else 'Page error'}: {page} returns HTTP {code}",
            category=BugCategory.navigation if nav else BugCategory.network,
            severity=Priority.high if code.startswith("5") or nav else Priority.medium,
            signature=f"http:{page}:{code}",
            description=detail,
            **common,
        )
    if a == "assert_no_console_errors":
        first = console[0] if console else detail
        return BugDraft(
            title=f"JavaScript error on {page}: {first.splitlines()[0][:120]}",
            category=BugCategory.functional,
            severity=Priority.high,
            signature=f"js:{page}:{_strip_volatile(first)}",
            description=detail,
            **common,
        )
    if a == "assert_no_failed_requests":
        bad = next((n for n in network if (n.get("status") or 0) >= 400 or n.get("failure")), None)
        target = _path(bad["url"]) if bad else page
        code = (bad or {}).get("status") or (bad or {}).get("failure") or "?"
        return BugDraft(
            title=f"Request failed: {(bad or {}).get('method', 'GET')} {target} -> {code}",
            category=BugCategory.network,
            severity=Priority.high if str(code).startswith("5") else Priority.medium,
            signature=f"req:{target}:{code}",
            description=detail,
            **common,
        )
    if a == "assert_no_horizontal_overflow":
        width = next((s.get("width") for s in test.steps if s["action"] == "set_viewport"), "?")
        return BugDraft(
            title=f"Horizontal overflow at {width}px on {page}",
            category=BugCategory.ui,
            severity=Priority.medium,
            signature=f"overflow:{page}:{width}",
            description=detail,
            **common,
        )
    if a in ("assert_field_invalid", "assert_max_length"):
        return BugDraft(
            title=f"Validation gap on {page}: {test.title}",
            category=BugCategory.validation,
            severity=Priority.high if a == "assert_field_invalid" else Priority.medium,
            signature=f"validation:{page}:{step.get('selector')}:{a}",
            description=detail,
            **common,
        )
    if a == "assert_no_a11y_violations":
        return BugDraft(
            title=f"Accessibility violations on {page}",
            category=BugCategory.accessibility,
            severity=Priority.high if "critical" in detail else Priority.medium,
            signature=f"a11y:{page}:{_strip_volatile(detail)}",
            description=detail,
            **common,
        )
    if a == "assert_url" and test.category in (TestCategory.form, TestCategory.input_validation):
        return BugDraft(
            title=f"Form accepted input it should reject: {test.title}",
            category=BugCategory.validation,
            severity=Priority.high,
            signature=f"validation:{page}:{test.title}",
            description=detail,
            **common,
        )
    if a == "assert_url":
        return BugDraft(
            title=f"Unexpected navigation: {test.title}",
            category=BugCategory.navigation,
            severity=Priority.high,
            signature=f"url:{test.start_url}:{step.get('value')}",
            description=detail,
            **common,
        )
    return BugDraft(
        title=f"Check failed: {test.title}",
        category=BugCategory.functional if test.category != TestCategory.responsive else BugCategory.ui,
        severity=Priority.medium,
        signature=f"{a}:{page}:{step.get('selector') or step.get('text')}",
        description=detail,
        **common,
    )


def reproduction(test: TestCase, failed_index: int, detail: str) -> list[str]:
    steps = [f"Open {test.start_url}"]
    for s in test.steps[: failed_index + 1]:
        text = s.get("description") or s["action"]
        if s["action"] == "fill":
            text = f"{text} with {s.get('value', '')!r}"
        steps.append(text)
    steps.append(f"Observed: {detail}")
    return steps


def fingerprint(signature: str) -> str:
    """Same signature = same underlying issue, whichever test or category surfaced it."""
    return hashlib.sha256(signature.encode()).hexdigest()


async def record_bug(
    db: AsyncSession, project_id: int, run_id: int, execution: TestExecution, test: TestCase
) -> tuple[Bug, bool]:
    """Create or update the bug for a failed execution. Returns (bug, is_new_or_reopened)."""
    step_result = execution.step_results[execution.failed_step]
    step = test.steps[execution.failed_step]
    draft = classify(step, step_result["detail"], test, execution.final_url or test.start_url,
                     execution.console_errors, execution.network_failures)
    if test.priority == Priority.critical:
        draft.severity = Priority.critical
    fp = fingerprint(draft.signature)
    now = datetime.now(UTC)
    evidence = {
        "run_id": run_id,
        "test_key": test.key,
        "console_logs": execution.console_errors[:20],
        "network_logs": execution.network_failures[:20],
        "screenshot_path": execution.screenshot_path,
        "reproduction_steps": reproduction(test, execution.failed_step, step_result["detail"]),
        "last_seen": now,
    }
    bug = await db.scalar(select(Bug).where(Bug.project_id == project_id, Bug.fingerprint == fp))
    if bug:
        reopened = bug.status == BugStatus.resolved
        bug.occurrences += 1
        if reopened:
            bug.status = BugStatus.open
        if _SEVERITY_ORDER.index(draft.severity) > _SEVERITY_ORDER.index(bug.severity):
            bug.severity = draft.severity
        for k, v in evidence.items():
            setattr(bug, k, v)
        return bug, reopened
    bug = Bug(
        project_id=project_id,
        fingerprint=fp,
        title=draft.title[:300],
        description=draft.description,
        category=draft.category,
        severity=draft.severity,
        affected_url=draft.affected_url,
        failed_step=draft.failed_step,
        first_seen=now,
        **evidence,
    )
    db.add(bug)
    await db.flush()
    return bug, True
