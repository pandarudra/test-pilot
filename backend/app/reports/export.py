"""Machine-readable run results: the JSON report (schema in schema.py) and JUnit XML built from it.

Both formats are produced from the same `Report`, so they cannot disagree. Neither contains anything that changes
between two exports of the same run (no export timestamp, stable ordering), which keeps them diffable and cacheable.

How TestPilot's outcomes appear in JUnit (documented in docs/api/REPORT_SCHEMA.md):

  passed                     a plain test case
  failed                     <failure type="ConfirmedDefect|SuspectedDefect">: the site is wrong
  flaky (failed, then passed) a test case that passes and carries <flakyFailure> (the Maven Surefire convention that
                             Jenkins, GitLab and others recognise) with the failing attempt. Never a clean pass
  error (infrastructure)     <error type="InfrastructureError">: TestPilot could not run the test; not a site defect
  needs_review, skipped      <skipped>: nothing was proven either way
  run cancelled/timed out/crashed, or tests that never ran
                             one extra test case, `testpilot.run`, with an <error type="IncompleteRun">, so a partial
                             run can never look like a green build
"""

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.executor.reliability import run_verdict
from app.models import Bug, BugStatus, JobStatus, Project, TestCase, TestRun
from app.reports import schema as S
from app.storage import url_for

VERSION = "0.1.0"
_INVALID_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")
MESSAGE_MAX = 1000
BODY_MAX = 20000
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _utc(dt: datetime | None) -> datetime | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(UTC)


def _natural(key: str) -> tuple:
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", key))


def _ev(path: str | None) -> str | None:
    return url_for(path)


def _assertions(step_results: list[dict]) -> list[S.Assertion]:
    out = []
    for s in step_results:
        status = s.get("status", "error")
        out.append(S.Assertion(
            index=int(s.get("index", len(out))), action=str(s.get("action", "")), description=str(s.get("description", "")),
            status=status if status in ("passed", "failed", "error") else "needs_review", detail=str(s.get("detail", "")),
        ))
    return out


def build_report(run: TestRun, project: Project, tests: dict[int, TestCase], bugs: list[Bug]) -> S.Report:
    """`run.executions` must be loaded. Pure: no database access, so it is easy to test with plain objects."""
    execs = sorted(run.executions, key=lambda e: _natural(e.test_key))
    by_suite: dict[str, list[S.TestResult]] = {}
    infra: list[S.InfrastructureError] = []
    counts: Counter = Counter()
    for e in execs:
        tc = tests.get(e.test_case_id) if e.test_case_id else None
        status = e.status.value if hasattr(e.status, "value") else str(e.status)
        counts[status] += 1
        if status == "error":
            infra.append(S.InfrastructureError(test_key=e.test_key, message=(e.error_message or "automation error")[:MESSAGE_MAX]))
        r = S.TestResult(
            key=e.test_key, title=e.test_title, category=tc.category.value if tc else "unknown",
            priority=tc.priority.value if tc else "unknown", start_url=tc.start_url if tc else "", final_url=e.final_url,
            status=status, reproducibility=e.reproducibility, duration_ms=e.duration_ms, failed_step=e.failed_step,  # type: ignore[arg-type]
            message=e.error_message,
            attempts=[
                S.Attempt(number=i, status=str(a.get("status", "")), failed_step=a.get("failed_step"), error=a.get("error"),
                          duration_ms=int(a.get("duration_ms") or 0))
                for i, a in enumerate(e.attempts or [], 1)
            ],
            assertions=_assertions(e.step_results or []), defect_id=e.bug_id,
            evidence=S.Evidence(screenshot=_ev(e.screenshot_path), console_errors=list(e.console_errors or []),
                                network_failures=list(e.network_failures or [])),
        )
        by_suite.setdefault(r.category, []).append(r)

    suites = []
    for name in sorted(by_suite):
        ts = by_suite[name]
        c = Counter(t.status for t in ts)
        suites.append(S.Suite(name=name, tests=ts, totals=S.Totals(
            tests=len(ts), passed=c["passed"], failed=c["failed"], flaky=c["flaky"], errors=c["error"],
            needs_review=c["needs_review"], skipped=c["skipped"], duration_ms=sum(t.duration_ms for t in ts))))

    kept = sorted(bugs, key=lambda b: b.id)
    cls = Counter(b.classification for b in kept if b.status != BugStatus.ignored)
    real = [b for b in kept if b.classification in ("confirmed", "suspected") and b.status != BugStatus.ignored]
    defects = [
        S.Defect(
            id=b.id, title=b.title, category=b.category.value, severity=b.severity.value, status=b.status.value,
            classification=b.classification, confidence=b.confidence, test_key=b.test_key, affected_url=b.affected_url,  # type: ignore[arg-type]
            description=b.description, reproduction_steps=list(b.reproduction_steps or []), occurrences=b.occurrences,
            first_seen=_utc(b.first_seen), last_seen=_utc(b.last_seen),  # type: ignore[arg-type]
            evidence=S.DefectEvidence(screenshot=_ev(b.screenshot_path), console_logs=list(b.console_logs or []),
                                      network_logs=list(b.network_logs or [])),
        )
        for b in kept
    ]

    executed = len(execs)
    incomplete = run.status != JobStatus.completed or executed < run.total
    started, finished = _utc(run.started_at), _utc(run.finished_at)
    return S.Report(
        generator=S.Generator(version=VERSION),
        project=S.ProjectInfo(id=project.public_id, name=project.name, base_url=project.base_url),
        run=S.RunInfo(
            id=run.id, status=run.status.value, verdict=run_verdict(run.status.value, run.passed, run.failed, run.errored),  # type: ignore[arg-type]
            started_at=started, finished_at=finished,
            duration_ms=int((finished - started).total_seconds() * 1000) if started and finished else None, error=run.error,
        ),
        environment=S.Environment(
            browser=S.Browser(engine=settings.browser_engine), flake_retries=settings.flake_retries,
            egress=S.Egress(filtering_proxy=True, os_isolated=run.os_isolated, private_targets_allowed=settings.allow_private_targets,
                            websockets_allowed=settings.egress_allow_websockets),
        ),
        summary=S.Summary(
            total=run.total, executed=executed, not_run=max(run.total - executed, 0), passed=counts["passed"], failed=counts["failed"],
            flaky=counts["flaky"], errors=counts["error"], needs_review=counts["needs_review"], skipped=counts["skipped"],
            defects=S.Defects(
                confirmed=cls["confirmed"], suspected=cls["suspected"], flaky=cls["flaky"], needs_clarification=cls["needs_clarification"],
                by_severity={s: sum(1 for b in real if b.severity.value == s) for s in sorted(SEVERITY_ORDER, key=SEVERITY_ORDER.get)},  # type: ignore[arg-type]
            ),
        ),
        suites=suites, defects=defects, infrastructure=S.Infrastructure(run_incomplete=incomplete, errors=infra),
    )


_SURROGATES = re.compile("[\ud800-\udfff]")


def _scrub(value):
    """Page text can hold unpaired surrogates (broken UTF-16 from a site); they cannot be encoded, so they become U+FFFD."""
    if isinstance(value, str):
        return _SURROGATES.sub("\ufffd", value)
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, dict):
        return {_scrub(k): _scrub(v) for k, v in value.items()}
    return value


def to_json(report: S.Report) -> str:
    return json.dumps(_scrub(report.model_dump(mode="json")), indent=2, ensure_ascii=False) + "\n"


# ---------- JUnit XML ----------


def _x(text: object, limit: int = BODY_MAX) -> str:
    s = _INVALID_XML.sub("�", str(text if text is not None else ""))
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _secs(ms: int | None) -> str:
    return f"{(ms or 0) / 1000:.3f}"


def _details(t: S.TestResult) -> str:
    lines = [f"Test: {t.key} {t.title}", f"Category: {t.category}  Priority: {t.priority}", f"Start URL: {t.start_url}", f"Final URL: {t.final_url}"]
    if t.reproducibility:
        lines.append(f"Reproducibility: {t.reproducibility}")
    if t.message:
        lines.append(f"Message: {t.message}")
    if t.attempts:
        lines.append("Attempts (each from a clean browser):")
        lines += [f"  {a.number}. {a.status}" + (f" at step {a.failed_step}" if a.failed_step is not None else "") + (f" - {a.error}" if a.error else "") for a in t.attempts]
    if t.assertions:
        lines.append("Steps:")
        lines += [f"  [{a.status}] {a.index}. {a.description or a.action}" + (f" - {a.detail}" if a.detail and a.status != "passed" else "") for a in t.assertions]
    if t.evidence.screenshot:
        lines.append(f"Screenshot: {t.evidence.screenshot}")
    for c in t.evidence.console_errors[:10]:
        lines.append(f"Console error: {c}")
    return "\n".join(lines)


def _first_failing_attempt(t: S.TestResult) -> str:
    bad = next((a for a in t.attempts if a.status in ("failed", "error")), None)
    if bad is None:
        return t.message or ""
    where = f"step {bad.failed_step}" if bad.failed_step is not None else "before the first step"
    return f"Attempt {bad.number} failed at {where}: {bad.error or t.message or ''}"


def to_junit(report: S.Report) -> str:
    defects = {d.id: d for d in report.defects}
    s = report.summary
    root = ET.Element("testsuites")
    incomplete = report.infrastructure.run_incomplete
    suites_el: list[ET.Element] = []

    for suite in report.suites:
        el = ET.Element("testsuite", name=_x(suite.name, 200), tests=str(suite.totals.tests), failures=str(suite.totals.failed),
                        errors=str(suite.totals.errors), skipped=str(suite.totals.skipped + suite.totals.needs_review),
                        time=_secs(suite.totals.duration_ms))
        if report.run.started_at:
            el.set("timestamp", report.run.started_at.strftime("%Y-%m-%dT%H:%M:%S"))
        props = ET.SubElement(el, "properties")
        for k, v in (
            ("testpilot.schema_version", report.schema_version), ("testpilot.run_id", report.run.id),
            ("testpilot.project", report.project.name), ("testpilot.base_url", report.project.base_url),
            ("testpilot.run_status", report.run.status), ("testpilot.verdict", report.run.verdict),
            ("testpilot.flaky_tests", suite.totals.flaky), ("testpilot.flake_retries", report.environment.flake_retries),
        ):
            ET.SubElement(props, "property", name=k, value=_x(v, 500))
        for t in suite.tests:
            tc = ET.SubElement(el, "testcase", classname=f"testpilot.{_x(suite.name, 100)}", name=_x(f"{t.key} {t.title}", 300), time=_secs(t.duration_ms))
            d = defects.get(t.defect_id) if t.defect_id else None
            # Child order is fixed by the Surefire schema: failure, flakyFailure, skipped, error, system-out.
            if t.status == "failed":
                kind = "ConfirmedDefect" if d and d.classification == "confirmed" else "SuspectedDefect"
                f = ET.SubElement(tc, "failure", message=_x(t.message or t.title, MESSAGE_MAX), type=kind)
                f.text = _x(_details(t) + (f"\nDefect #{d.id} [{d.severity}, confidence {d.confidence}]: {d.title}" if d else ""))
            elif t.status == "flaky":
                f = ET.SubElement(tc, "flakyFailure", message=_x("Flaky: failed, then passed when re-run. " + _first_failing_attempt(t), MESSAGE_MAX), type="FlakyFailure")
                ET.SubElement(f, "stackTrace").text = _x(_details(t))
            elif t.status in ("skipped", "needs_review"):
                ET.SubElement(tc, "skipped", message=_x(("Needs review: " if t.status == "needs_review" else "") + (t.message or "not run"), MESSAGE_MAX))
            elif t.status == "error":
                e = ET.SubElement(tc, "error", message=_x(t.message or "automation error", MESSAGE_MAX), type="InfrastructureError")
                e.text = _x("TestPilot could not execute this test. This says nothing about the site.\n" + _details(t))
            ET.SubElement(tc, "system-out").text = _x(_details(t))
        suites_el.append(el)

    total_errors = s.errors
    if incomplete:  # a partial run must never look green
        el = ET.Element("testsuite", name="testpilot-run", tests="1", failures="0", errors="1", skipped="0", time="0.000")
        tc = ET.SubElement(el, "testcase", classname="testpilot.run", name="testpilot.run completed", time="0.000")
        why = f"TestPilot run {report.run.id} did not complete: {report.run.status} (verdict {report.run.verdict}); {s.executed} of {s.total} tests ran."
        e = ET.SubElement(tc, "error", message=_x(why, MESSAGE_MAX), type="IncompleteRun")
        e.text = _x(why + (f"\n{report.run.error}" if report.run.error else ""))
        suites_el.append(el)
        total_errors += 1

    if not suites_el:  # an empty run: still a valid document, with one empty suite
        suites_el.append(ET.Element("testsuite", name="testpilot", tests="0", failures="0", errors="0", skipped="0", time="0.000"))

    root.set("name", _x(f"TestPilot: {report.project.name} (run {report.run.id})", 300))
    root.set("tests", str(s.executed + (1 if incomplete else 0)))
    root.set("failures", str(s.failed))
    root.set("errors", str(total_errors))
    root.set("time", _secs(report.run.duration_ms))
    root.extend(suites_el)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


# ---------- loading ----------


async def load_report(db: AsyncSession, run_id: int) -> S.Report:
    run = await db.scalar(select(TestRun).where(TestRun.id == run_id).options(selectinload(TestRun.executions)))
    if run is None:
        raise LookupError("run not found")
    project = await db.get(Project, run.project_id)
    case_ids = {e.test_case_id for e in run.executions if e.test_case_id}
    tests = {t.id: t for t in await db.scalars(select(TestCase).where(TestCase.id.in_(case_ids)))} if case_ids else {}
    bug_ids = {e.bug_id for e in run.executions if e.bug_id}
    bugs = list(await db.scalars(select(Bug).where(Bug.id.in_(bug_ids)))) if bug_ids else []
    return build_report(run, project, tests, bugs)  # type: ignore[arg-type]


def schema_json() -> str:
    return json.dumps(S.Report.model_json_schema(), indent=2, sort_keys=False) + "\n"
