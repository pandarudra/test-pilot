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

from app.executor.reliability import (
    NEEDS_CLARIFICATION,
    bug_classification,
    confidence,
    stronger,
)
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
    status: BugStatus = BugStatus.open  # needs_review = a question for the owner, not a proven defect
    proposal: str | None = None


def _path(url: str) -> str:
    p = urlsplit(url)
    return f"{p.netloc}{p.path or '/'}"


def _strip_volatile(text: str) -> str:
    """Remove line/column numbers and hex ids so the same error from different loads matches."""
    return re.sub(r":\d+:\d+|0x[0-9a-f]+|\b\d{4,}\b", "", text)[:300]


# What a control with this label is normally expected to do. A proposal for the owner to confirm, never a verdict.
_PROPOSALS = (
    (("add to cart", "add to basket", "buy", "add "), "Add the item to the cart, then show a confirmation or update the cart count."),
    (("subscribe", "newsletter", "notify"), "Take the email address and show a confirmation (or an error for a bad address)."),
    (("checkout", "pay", "place order", "order"), "Go to the next checkout step, or explain why the order cannot continue."),
    (("search", "find"), "Show results for what was typed."),
    (("save", "update", "apply", "confirm"), "Store the change and confirm it, or show a validation error."),
    (("send", "submit", "contact", "message"), "Send the form and confirm it, or show what is missing."),
    (("download", "export"), "Start a file download."),
    (("share", "copy"), "Copy or share the link and say so."),
    (("menu", "toggle", "expand", "show", "more", "details", "filter", "sort", "close", "open"), "Reveal, hide or reorder content on the page."),
    (("log in", "login", "sign in", "sign up", "register"), "Authenticate or create the account, then move into the signed-in area."),
)


def propose_behavior(label: str) -> str:
    low = f" {label.lower()} "
    for words, text in _PROPOSALS:
        if any(w in low for w in words):
            return text
    return "Do something the visitor can see: change the page, open something, or confirm the action."


def _label(test: TestCase) -> str:
    quoted = re.search(r"'(.+?)'", test.title)
    if quoted:
        return quoted.group(1)
    click = next((s for s in test.steps if s["action"] == "click"), None)
    return (click or {}).get("description", "").removeprefix("Click ").strip("' ") or "this control"


def _start_page(test: TestCase) -> str:
    return _path(test.start_url)


def classify(step: dict, detail: str, test: TestCase, url: str, console: list[str], network: list[dict]) -> BugDraft:
    a = step["action"]
    page = _path(url)
    common = {"affected_url": url, "failed_step": f"{step['action']}: {step.get('description') or ''}".strip(": ")}

    if a == "assert_effect":
        label = _label(test) if test.category == TestCategory.button else test.title.split(": ", 1)[-1]
        click = next((s for s in test.steps if s["action"] == "click"), {})
        what = f"'{label}'"
        return BugDraft(
            title=f"{what} has no visible effect on {_start_page(test)}: what should it do?",
            category=BugCategory.functional,
            severity=Priority.low,
            signature=f"noeffect:{_start_page(test)}:{click.get('selector') or label}",
            description=(
                f"{detail}. TestPilot cannot tell whether this is intentional (for example analytics only) or a defect. "
                "Mark it 'Works as intended', or describe what it should do and it becomes a bug."
            ),
            status=BugStatus.needs_review,
            proposal=propose_behavior(label),
            **common,
        )
    if step.get("soft"):
        shown = step.get("text") or step.get("selector") or step.get("value") or a
        why = (step.get("description") or "").removeprefix("AI flagged: ")
        return BugDraft(
            title=(f"Is this right? \"{str(step['text'])[:80]}\" ({test.title.removeprefix('Journey: ')[:80]})" if step.get("text")
                   else f"Is this right? {test.title[:200]}"),
            category=BugCategory.functional,
            severity=Priority.low,
            signature=f"soft:{_start_page(test)}:{a}:{shown}",
            description=f"{detail}. The AI suspected a problem: {why or 'an expectation it proposed was not met'}. "
            "It is a guess, so confirm whether the site is wrong or the AI was.",
            status=BugStatus.needs_review,
            proposal=None,
            **common,
        )
    if a == "assert_no_bad_text":
        shown = detail.split(": ", 1)[-1][:160]
        return BugDraft(
            title=f"Broken text on {page}: {shown}",
            category=BugCategory.ui,
            severity=Priority.medium,
            signature=f"badtext:{page}:{_strip_volatile(shown)[:80]}",
            description=detail,
            **common,
        )
    if a == "assert_no_success_feedback" or (
        a == "assert_field_invalid" and detail.startswith("Form was submitted")
    ):
        return BugDraft(
            title=f"Form on {_start_page(test)} accepts input it should reject",
            category=BugCategory.validation,
            severity=Priority.high,
            signature=f"submit-accepted:{_start_page(test)}",
            description=detail,
            **common,
        )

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
            title=f"Horizontal overflow on {page} on small screens",
            category=BugCategory.ui,
            severity=Priority.medium,
            signature=f"overflow:{page}",  # one defect, whichever viewport width exposed it
            description=f"At {width}px wide: {detail}",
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
            title=f"Form on {_start_page(test)} accepts input it should reject",
            category=BugCategory.validation,
            severity=Priority.high,
            signature=f"submit-accepted:{_start_page(test)}",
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
    db: AsyncSession, project_id: int, run_id: int, execution: TestExecution, test: TestCase, index: int | None = None
) -> tuple[Bug, bool]:
    """Create or update the bug (or question) for one step of an execution. Returns (bug, is_new_or_reopened)."""
    index = execution.failed_step if index is None else index
    step_result = execution.step_results[index]
    step = test.steps[index]
    draft = classify(step, step_result["detail"], test, execution.final_url or test.start_url,
                     execution.console_errors, execution.network_failures)
    if test.priority == Priority.critical and draft.status == BugStatus.open:
        draft.severity = Priority.critical
    fp = fingerprint(draft.signature)
    now = datetime.now(UTC)
    # How far to trust it comes from how the failure reproduced, never from the AI. Questions are a different thing:
    # nothing is claimed, so they carry no confidence.
    if draft.status == BugStatus.needs_review:
        cls, conf = NEEDS_CLARIFICATION, None
    else:
        cls, conf = bug_classification(execution.reproducibility), confidence(execution.reproducibility, len(execution.attempts))
    evidence = {
        "run_id": run_id,
        "test_key": test.key,
        "console_logs": execution.console_errors[:20],
        "network_logs": execution.network_failures[:20],
        "screenshot_path": execution.screenshot_path,
        "reproduction_steps": reproduction(test, index, step_result["detail"]),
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
        if cls == bug.classification:
            bug.confidence = max(conf or 0, bug.confidence or 0) if conf is not None else bug.confidence
        elif stronger(bug.classification, cls):  # seen flaky before, reproduces now: better evidence wins
            bug.classification, bug.confidence = cls, conf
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
        status=draft.status,
        classification=cls,
        confidence=conf,
        proposal=draft.proposal,
        first_seen=now,
        **evidence,
    )
    db.add(bug)
    await db.flush()
    return bug, True
