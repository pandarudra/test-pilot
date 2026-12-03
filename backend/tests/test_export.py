"""JUnit XML and JSON exports: schema validity, status mapping, escaping, determinism, scale, and the HTTP endpoints."""

import copy
import json
import random
import time
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import jsonschema
import pytest
import xmlschema

from app.config import settings
from app.main import app
from app.models import ExecutionStatus, JobStatus
from app.reports import export
from app.reports import schema as S
from tests import report_fixtures as F
from tests.conftest import make_client

pytestmark = pytest.mark.anyio

DOCS = Path(__file__).resolve().parents[2] / "docs" / "api"
XSD = Path(__file__).parent / "schemas"
JENKINS = xmlschema.XMLSchema(str(XSD / "junit-10.xsd"))
SUREFIRE = xmlschema.XMLSchema(str(XSD / "surefire-test-report.xsd"))
JSON_SCHEMA = S.Report.model_json_schema()


@pytest.fixture(autouse=True)
def stable_environment(monkeypatch):
    """The examples describe production defaults, not the test environment (which allows private targets)."""
    monkeypatch.setattr(export, "settings", replace(settings, allow_private_targets=False, flake_retries=2, egress_allow_websockets=False, browser_engine="chrome"))


def report(name: str) -> S.Report:
    r, tests, bugs = F.SCENARIOS[name]()
    return export.build_report(r, F.PROJECT, tests, bugs)


def validate_xml(xml: str) -> ET.Element:
    """Valid against the Jenkins JUnit schema (whole document) and the Maven Surefire schema (each suite)."""
    JENKINS.validate(xml)
    root = ET.fromstring(xml)
    for suite in root.findall("testsuite"):
        SUREFIRE.validate(ET.tostring(suite, encoding="unicode"))
    return root


# ---------- JSON ----------


@pytest.mark.parametrize("name", sorted(F.SCENARIOS))
def test_json_reports_validate_against_the_published_schema(name):
    doc = json.loads(export.to_json(report(name)))
    jsonschema.Draft202012Validator(JSON_SCHEMA).validate(doc)
    jsonschema.Draft202012Validator(json.loads((DOCS / "report.schema.json").read_text())).validate(doc)
    assert doc["schema_version"] == "1.0" and doc["generator"]["name"] == "TestPilot"
    S.Report.model_validate(doc)  # and it round-trips into the model


def test_the_committed_schema_and_examples_are_current():
    """If this fails, run `uv run python -m tests.report_fixtures` and commit the result."""
    assert (DOCS / "report.schema.json").read_text() == export.schema_json()
    for name in F.SCENARIOS:
        assert (DOCS / "examples" / f"{name}.json").read_text() == export.to_json(report(name)), name


def test_the_schema_rejects_malformed_reports():
    good = json.loads(export.to_json(report("failed")))
    v = jsonschema.Draft202012Validator(JSON_SCHEMA)
    for mutate in (
        lambda d: d.pop("summary"),
        lambda d: d.update(schema_version="2.0"),
        lambda d: d["run"].update(verdict="great"),
        lambda d: d["summary"].update(total="many"),
        lambda d: d["suites"][0]["tests"][0].update(status="mostly_passed"),
        lambda d: d.update(unexpected=1),
        lambda d: d["defects"][0].update(classification="definitely"),
    ):
        bad = copy.deepcopy(good)
        mutate(bad)
        assert list(v.iter_errors(bad)), mutate


def test_the_json_is_deterministic_and_ordered():
    r, tests, bugs = F.failed()
    a = export.to_json(export.build_report(r, F.PROJECT, tests, bugs))
    random.shuffle(r.executions)
    random.shuffle(bugs)
    b = export.to_json(export.build_report(r, F.PROJECT, tests, bugs))
    assert a == b
    doc = json.loads(a)
    keys = [t["key"] for s in doc["suites"] for t in s["tests"]]
    assert keys == sorted(keys)
    assert "generated_at" not in a  # nothing that changes between two exports of the same run


def test_natural_ordering_of_test_keys():
    ex = [F.execution(n, f"t{n}", ExecutionStatus.passed) for n in (10, 2, 1, 100)]
    r = F.run(ex)
    doc = export.build_report(r, F.PROJECT, F.cases(ex), [])
    assert [t.key for t in doc.suites[0].tests] == ["TC-001", "TC-002", "TC-010", "TC-100"]


def test_the_json_keeps_flaky_and_infrastructure_apart_from_defects():
    flaky = report("flaky")
    assert flaky.run.verdict == "partially_failed" or flaky.run.verdict == "passed"
    assert (flaky.summary.flaky, flaky.summary.failed, flaky.summary.passed) == (1, 0, 1)
    assert flaky.summary.defects.flaky == 1 and flaky.summary.defects.confirmed == 0
    t = flaky.suites[0].tests[1]
    assert t.status == "flaky" and t.reproducibility == "intermittent" and [a.status for a in t.attempts] == ["failed", "passed"]
    infra = report("infrastructure_error")
    assert infra.run.verdict == "infrastructure_error" and infra.summary.errors == 2 and infra.summary.failed == 0
    assert infra.summary.defects.confirmed == 0 and len(infra.infrastructure.errors) == 2
    failed = report("failed")
    assert failed.summary.defects.confirmed == 1 and failed.summary.defects.by_severity["high"] == 1
    assert failed.defects[0].confidence == 0.95 and failed.defects[0].evidence.screenshot == "/evidence/runs/1/TC-002.png"
    assert [a.number for a in failed.suites[0].tests[1].attempts] == [1, 2, 3]
    assert report("passed").summary.defects.confirmed == 0 and report("passed").run.verdict == "passed"


def test_evidence_paths_are_api_relative_never_filesystem_paths():
    text = export.to_json(report("failed")) + export.to_junit(report("failed"))
    assert "/home/" not in text and str(settings.storage_dir) not in text
    assert "/evidence/runs/1/TC-002.png" in text


# ---------- JUnit ----------


@pytest.mark.parametrize("name", sorted(F.SCENARIOS))
def test_junit_validates_against_both_schemas(name):
    validate_xml(export.to_junit(report(name)))


def cases_of(root: ET.Element) -> dict[str, ET.Element]:
    return {tc.get("name").split(" ")[0]: tc for tc in root.iter("testcase")}


def test_every_outcome_has_its_documented_junit_form():
    root = validate_xml(export.to_junit(report("failed")))
    tcs = cases_of(root)
    assert tcs["TC-001"].find("failure") is None and tcs["TC-001"].find("error") is None
    f = tcs["TC-002"].find("failure")
    assert f is not None and f.get("type") == "ConfirmedDefect" and "changed nothing" in f.get("message") and "Defect #1" in f.text
    assert root.get("failures") == "1" and root.get("errors") == "0" and root.get("tests") == "3"

    flaky = cases_of(validate_xml(export.to_junit(report("flaky"))))["TC-002"]
    assert flaky.find("failure") is None and flaky.find("error") is None  # not an application failure...
    ff = flaky.find("flakyFailure")
    assert ff is not None and ff.get("type") == "FlakyFailure" and "failed, then passed" in ff.get("message")  # ...and not a silent pass
    assert "Attempts" in ff.find("stackTrace").text

    root = validate_xml(export.to_junit(report("infrastructure_error")))
    errs = [tc.find("error") for tc in root.iter("testcase")]
    assert [e.get("type") for e in errs] == ["InfrastructureError"] * 2 and root.get("errors") == "2" and root.get("failures") == "0"
    assert "says nothing about the site" in errs[0].text


def test_suspected_defects_are_labelled_as_such():
    r, tests, bugs = F.failed()
    bugs[0].classification, bugs[0].confidence = "suspected", 0.5
    root = validate_xml(export.to_junit(export.build_report(r, F.PROJECT, tests, bugs)))
    assert cases_of(root)["TC-002"].find("failure").get("type") == "SuspectedDefect"


def test_questions_and_skips_are_skipped_not_failed():
    ex = [F.execution(1, "ok", ExecutionStatus.passed), F.execution(2, "ask", ExecutionStatus.review, error_message="Does Subscribe do anything?"),
          F.execution(3, "nope", ExecutionStatus.skipped, error_message="engine lacks screenshots")]
    root = validate_xml(export.to_junit(export.build_report(F.run(ex), F.PROJECT, F.cases(ex), [])))
    tcs = cases_of(root)
    assert tcs["TC-002"].find("skipped").get("message").startswith("Needs review") and tcs["TC-003"].find("skipped") is not None
    assert (root.get("failures"), root.get("errors")) == ("0", "0")


@pytest.mark.parametrize("status", [JobStatus.cancelled, JobStatus.timed_out, JobStatus.failed])
def test_an_incomplete_run_never_looks_green(status):
    ex = [F.execution(1, "ran", ExecutionStatus.passed), F.execution(2, "ran too", ExecutionStatus.passed)]
    r = F.run(ex, status=status, total=5, error="Job timed out" if status == JobStatus.timed_out else None)
    rep = export.build_report(r, F.PROJECT, F.cases(ex), [])
    assert rep.infrastructure.run_incomplete and rep.summary.not_run == 3
    root = validate_xml(export.to_junit(rep))
    e = cases_of(root)["testpilot.run"].find("error")
    assert e.get("type") == "IncompleteRun" and "2 of 5" in e.get("message") and root.get("errors") == "1"
    assert rep.run.verdict == {JobStatus.cancelled: "cancelled", JobStatus.timed_out: "timed_out", JobStatus.failed: "infrastructure_error"}[status]


def test_a_complete_run_has_no_incomplete_marker():
    assert "IncompleteRun" not in export.to_junit(report("passed")) and not report("passed").infrastructure.run_incomplete


def test_an_empty_run_is_valid_xml_and_json():
    r = F.run([], total=0)
    rep = export.build_report(r, F.PROJECT, {}, [])
    root = validate_xml(export.to_junit(rep))
    assert root.get("tests") == "0" and len(root.findall("testsuite")) == 1
    jsonschema.Draft202012Validator(JSON_SCHEMA).validate(json.loads(export.to_json(rep)))
    assert rep.suites == [] and rep.summary.executed == 0


EVIL = "Fish & <Chips> \"quoted\" 'single' ]]> <![CDATA[x]]> </testcase><testcase name=\"injected\"/> \u00fc \u4e2d\u6587 \U0001f680 " + chr(0x202E) + "RTL"


def test_escaping_unicode_and_control_characters():
    nasty = EVIL + " \x00\x01\x08\x0b\x0c\x1b\x7f \ud800 ￾ end"
    ex = [F.execution(1, nasty, ExecutionStatus.failed, error_message=nasty, console_errors=[nasty], failed_step=0,
                      step_results=[{"index": 0, "action": "assert_text_visible", "description": nasty, "status": "failed", "detail": nasty}])]
    rep = export.build_report(F.run(ex), F.PROJECT, {1: F.case(1, nasty)}, [F.bug(1, nasty, "confirmed", 0.95, test_key="TC-001")])
    xml = export.to_junit(rep)
    root = validate_xml(xml)  # well-formed despite everything above
    assert len(list(root.iter("testcase"))) == 1  # the injected </testcase><testcase> stayed text
    assert "\x00" not in xml and "\x1b" not in xml
    tc = next(root.iter("testcase"))
    assert "Fish & <Chips>" in tc.get("name") and "中文" in tc.get("name") and "\U0001f680" in tc.get("name")
    assert "injected" not in [t.get("name") for t in root.iter("testcase")]
    title = json.loads(export.to_json(rep))["suites"][0]["tests"][0]["title"]
    assert title.startswith("Fish & <Chips>") and "\u4e2d\u6587" in title and "\ud800" not in title and "\x00" in title  # JSON keeps the text, minus unencodable surrogates


def test_huge_messages_are_truncated_in_xml():
    big = "x" * 2_000_000
    ex = [F.execution(1, "big", ExecutionStatus.failed, error_message=big, console_errors=[big] * 50, failed_step=0)]
    xml = export.to_junit(export.build_report(F.run(ex), F.PROJECT, F.cases(ex), []))
    assert len(xml) < 200_000
    validate_xml(xml)


def test_a_large_run_exports_quickly_and_validly():
    ex = [F.execution(n, f"Test number {n}", [ExecutionStatus.passed, ExecutionStatus.failed, ExecutionStatus.flaky, ExecutionStatus.error][n % 4],
                      failed_step=1 if n % 4 else None, error_message="boom" if n % 4 else None) for n in range(1, 5001)]
    r = F.run(ex)
    started = time.perf_counter()
    rep = export.build_report(r, F.PROJECT, F.cases(ex), [])
    xml, js = export.to_junit(rep), export.to_json(rep)
    assert time.perf_counter() - started < 15
    root = validate_xml(xml)
    assert root.get("tests") == "5000" and root.get("failures") == "1250" and root.get("errors") == "1250"
    assert json.loads(js)["summary"]["executed"] == 5000


def test_the_junit_is_deterministic():
    r, tests, bugs = F.flaky()
    a = export.to_junit(export.build_report(r, F.PROJECT, tests, bugs))
    random.shuffle(r.executions)
    assert a == export.to_junit(export.build_report(r, F.PROJECT, tests, bugs))


# ---------- over HTTP ----------


async def persist(user: str, scenario: str = "failed", status: JobStatus = JobStatus.completed) -> tuple[str, int]:
    """Store a scenario in the database as `user`'s project; returns (project public id, run id)."""
    from app.db import SessionLocal
    from app.models import Bug, Project, TestCase, TestExecution, TestRun

    r, tests, bugs = F.SCENARIOS[scenario]()
    async with SessionLocal() as db:
        project = Project(owner_id=user, name="Shop", base_url="https://staging.shop.example/")
        db.add(project)
        await db.flush()
        for t in tests.values():
            db.add(TestCase(project_id=project.id, key=t.key, title=t.title, category=t.category, priority=t.priority, start_url=t.start_url, steps=[]))
        run = TestRun(project_id=project.id, status=status, total=r.total, passed=r.passed, failed=r.failed, errored=r.errored, flaky=r.flaky,
                      started_at=datetime(2026, 12, 3, 10, 0, tzinfo=UTC), finished_at=datetime(2026, 12, 3, 10, 1, tzinfo=UTC), log=[])
        db.add(run)
        await db.flush()
        bug_ids = {}
        for b in bugs:
            row = Bug(project_id=project.id, run_id=run.id, test_key=b.test_key, fingerprint=b.fingerprint, title=b.title, description=b.description,
                      category=b.category, severity=b.severity, status=b.status, affected_url=b.affected_url, reproduction_steps=b.reproduction_steps,
                      console_logs=b.console_logs, network_logs=b.network_logs, screenshot_path=b.screenshot_path, classification=b.classification,
                      confidence=b.confidence, first_seen=b.first_seen, last_seen=b.last_seen)
            db.add(row)
            await db.flush()
            bug_ids[b.id] = row.id
        for e in r.executions:
            db.add(TestExecution(run_id=run.id, test_key=e.test_key, test_title=e.test_title, status=e.status, step_results=e.step_results, attempts=e.attempts,
                                 reproducibility=e.reproducibility, failed_step=e.failed_step, error_message=e.error_message, final_url=e.final_url,
                                 console_errors=e.console_errors, network_failures=e.network_failures, screenshot_path=e.screenshot_path,
                                 bug_id=bug_ids.get(e.bug_id), duration_ms=e.duration_ms))
        await db.commit()
        return project.public_id, run.id


def bearer(token: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("10.2.2.2", 1)), base_url="http://t", headers={"Authorization": f"Bearer {token}"})


async def test_the_endpoints_serve_valid_reports(db_ready):
    _, run_id = await persist("alice", "flaky")
    async with make_client("alice") as c:
        x = await c.get(f"/api/runs/{run_id}/report.junit.xml")
        assert x.status_code == 200 and x.headers["content-type"].startswith("application/xml")
        root = validate_xml(x.text)
        assert cases_of(root)["TC-002"].find("flakyFailure") is not None
        j = await c.get(f"/api/runs/{run_id}/report.json?download=true")
        assert j.status_code == 200 and "attachment" in j.headers["content-disposition"]
        jsonschema.Draft202012Validator(JSON_SCHEMA).validate(j.json())
        assert j.json()["run"]["id"] == run_id and j.json()["summary"]["flaky"] == 1
        assert (await c.get(f"/api/runs/{run_id}/report.json")).text == j.text  # byte-identical on every call


async def test_a_run_still_in_progress_cannot_be_exported_yet(db_ready):
    _, run_id = await persist("alice", "passed", status=JobStatus.running)
    async with make_client("alice") as c:
        for fmt in ("junit.xml", "json"):
            r = await c.get(f"/api/runs/{run_id}/report.{fmt}")
            assert r.status_code == 409 and "still running" in r.json()["detail"]


async def test_exports_respect_tenants_and_scopes(db_ready):
    _, run_id = await persist("alice", "failed")
    async with make_client("bob") as bob:
        assert (await bob.get(f"/api/runs/{run_id}/report.json")).status_code == 404
        assert (await bob.get(f"/api/runs/{run_id}/report.junit.xml")).status_code == 404
        bob_tok = (await bob.post("/api/tokens", json={"name": "b", "scopes": ["reports:read"]})).json()["token"]
    async with make_client("alice") as alice:
        ok = (await alice.post("/api/tokens", json={"name": "a", "scopes": ["reports:read"]})).json()["token"]
        runs_only = (await alice.post("/api/tokens", json={"name": "a2", "scopes": ["runs:read"]})).json()["token"]
    async with bearer(bob_tok) as c:
        assert (await c.get(f"/api/runs/{run_id}/report.json")).status_code == 404
    async with bearer(runs_only) as c:
        assert (await c.get(f"/api/runs/{run_id}/report.json")).status_code == 403
        assert (await c.get(f"/api/runs/{run_id}/report.junit.xml")).status_code == 403
    async with bearer(ok) as c:
        assert (await c.get(f"/api/runs/{run_id}/report.json")).status_code == 200
        assert (await c.get(f"/api/runs/{run_id}/report.junit.xml")).status_code == 200
        assert (await c.get("/api/runs/999999/report.json")).status_code == 404


async def test_concurrent_exports_are_consistent(db_ready):
    import asyncio

    _, run_id = await persist("alice", "failed")
    async with make_client("alice") as c:
        results = await asyncio.gather(*[c.get(f"/api/runs/{run_id}/report.json") for _ in range(20)], *[c.get(f"/api/runs/{run_id}/report.junit.xml") for _ in range(20)])
    assert {r.status_code for r in results} == {200}
    assert len({r.text for r in results[:20]}) == 1 and len({r.text for r in results[20:]}) == 1
