"""Saved logins, the full-site crawl behind them, section analytics, the Excel workbook and the Playwright export.

The browser test is the redaction canary: the session secret of the fixture site must not appear in anything the API
returns, exports or stores in its database."""

import io
import json
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

from app import login_session, metrics
from app.browser import open_session
from app.config import settings
from app.explorer.crawler import inspect_page
from app.main import app, lifespan
from app.reports import playwright, workbook
from tests.conftest import make_client
from tests.fixture_server import AUTH_VALUE
from tests.test_e2e import wait_for

needs_browser = pytest.mark.skipif(shutil.which("agent-browser") is None, reason="agent-browser CLI not installed")


def _case(**kw):
    base = {
        "id": 1, "key": "TC-001", "title": "Page loads", "description": "", "category": "functional", "priority": "high",
        "preconditions": [], "start_url": "http://site.test/settings/profile", "expected_result": "Loads", "enabled": True,
        "source": "rule", "steps": [{"action": "assert_http_ok", "description": "ok"}],
    }
    return SimpleNamespace(**(base | kw))


def test_sections_come_from_the_first_path_segment():
    assert [metrics.section_of(u) for u in (
        "http://a.test/", "http://a.test/index.html", "http://a.test/settings/profile?x=1", "http://a.test/fact-find.html", "",
    )] == ["Home", "Home", "Settings", "Fact find", "Home"]


def test_workbook_has_the_sheets_charts_and_never_turns_site_text_into_a_formula():
    evil = '=HYPERLINK("http://evil.test","click")'
    project = SimpleNamespace(name="Demo", base_url="http://site.test/")
    data = workbook.build(project, [_case(title=evil)], None, [], [])
    z = zipfile.ZipFile(io.BytesIO(data))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    names = [s.get("name") for s in ElementTree.fromstring(z.read("xl/workbook.xml")).find("m:sheets", ns)]
    assert names == ["Dashboard", "Sections", "Test Cases", "Execution Log", "Defects", "Test Script", "Lists & Setup", "Guide"]
    assert len([n for n in z.namelist() if n.startswith("xl/charts/chart")]) == 5
    sheets = [ElementTree.fromstring(z.read(n)) for n in z.namelist() if n.startswith("xl/worksheets/sheet")]
    formulas = [f.text or "" for s in sheets for f in s.iter(f"{{{ns['m']}}}f")]
    assert formulas and not any("HYPERLINK" in f for f in formulas)
    assert "evil.test" in z.read("xl/sharedStrings.xml").decode()  # kept, as plain text
    assert not any(n.startswith("xl/externalLinks") for n in z.namelist())


def test_playwright_code_quotes_site_text_and_keeps_logins_out():
    case = _case(
        title='Button "x"; process.exit(1) //\n', preconditions=[login_session.AUTH_PRECONDITION], enabled=False,
        steps=[
            {"action": "click", "selector": 'button[aria-label="a\\"b"]', "description": "line\nbreak(); evil()"},
            {"action": "assert_url", "match": "path_equals", "value": "/done"},
            {"action": "assert_no_a11y_violations"},
        ],
    )
    code = playwright.spec([case], "http://site.test/app", "demo\nevil()")
    assert "test.skip(" in code and "test.fixme(true" in code and "storageState" in code
    assert json.dumps('button[aria-label="a\\"b"]') in code
    assert not any(line.strip().startswith(("evil()", "break()")) for line in code.splitlines())


@pytest.mark.anyio
async def test_saving_on_another_host_names_both_hosts(monkeypatch):
    async def current():
        return "https://app.site.test/home"

    session = login_session.Interactive(SimpleNamespace(get_current_url=current), "https://www.site.test/")
    monkeypatch.setitem(login_session._open, "p", session)
    with pytest.raises(login_session.LoginError, match=r"on app\.site\.test.*tests www\.site\.test.*create a project"):
        await login_session.finish("p")


def test_saved_login_is_encrypted_and_scrubbed():
    state = json.dumps({"cookies": [{"name": "s", "value": "cookie-secret-123"}],
                        "origins": [{"localStorage": [{"name": "auth", "value": json.dumps({"token": "nested-token-abcdef"})}]}]}).encode()
    saved = login_session.save("unit-test", state, "http://site.test/home")
    blob = (settings.storage_dir / "sessions" / "unit-test.bin").read_bytes()
    assert b"cookie-secret" not in blob and login_session.load("unit-test").state == state
    assert login_session.redact(["got nested-token-abcdef and cookie-secret-123"], saved.secrets) == ["got [redacted] and [redacted]"]
    login_session.forget("unit-test")
    assert login_session.load("unit-test") is None


@needs_browser
@pytest.mark.anyio
async def test_exploration_waits_for_an_app_that_renders_after_load(fixture_site):
    async with open_session("explore") as browser:
        inv, _ = await inspect_page(browser, f"{fixture_site}/slow-app.html")
    assert inv["title"] == "Workspace" and [link["text"] for link in inv["links"]] == ["Cases"]


@needs_browser
@pytest.mark.anyio
async def test_login_then_explore_run_and_export_without_leaking_the_session(db_ready, fixture_site):
    outputs: list[str] = []

    async with lifespan(app), make_client("owner") as c:
        async def get(url: str):
            r = await c.get(url)
            assert r.status_code == 200, f"{url}: {r.status_code} {r.text[:300]}"
            outputs.append(r.text)
            return r

        r = await c.post("/api/projects", json={"name": "Private", "base_url": fixture_site + "/signin.html", "authorized": True})
        pid = r.json()["id"]
        login = f"/api/projects/{pid}/login"

        # Sign in the way a person does: look at the page, click, type.
        assert (await c.post(f"{login}/browser", json={})).status_code == 201
        shot = await c.get(f"{login}/browser/screen")
        assert shot.content.startswith(b"\x89PNG") and shot.headers["x-page-url"].endswith("/signin.html")
        early = await c.post(f"{login}/save")
        assert early.status_code == 409 and "password field" in early.json()["detail"]
        browser = login_session._open[pid].browser
        boxes = json.loads(await browser.evaluate(
            "JSON.stringify([...document.querySelectorAll('input')].map(e => { const r = e.getBoundingClientRect(); "
            "return [(r.x + r.width / 2) / innerWidth, (r.y + r.height / 2) / innerHeight] }))"))
        for (x, y), text in zip(boxes, ["me@site.test", "-pass word"], strict=True):
            for body in ({"type": "click", "x": x, "y": y}, {"type": "type", "text": text}):
                assert (await c.post(f"{login}/browser/input", json=body)).status_code == 204
        assert (await c.post(f"{login}/browser/input", json={"type": "press", "key": "Enter"})).status_code == 204
        for _ in range(20):
            s = await c.get(f"{login}/browser/screen")
            assert s.status_code == 200, s.text
            if s.headers["x-page-url"].endswith("/private/home.html"):
                break
        saved = await c.post(f"{login}/save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["saved"] and not saved.json()["open"]
        outputs.append(saved.text)

        # Another user gets nothing.
        async with make_client("intruder") as other:
            assert (await other.get(login)).status_code == 404

        r = await c.post(f"/api/projects/{pid}/explorations")
        exp = await wait_for(c, f"/api/explorations/{r.json()['id']}")
        assert exp["status"] == "completed", exp
        await get(f"/api/explorations/{exp['id']}")
        tree = (await get(f"/api/explorations/{exp['id']}/tree")).json()
        seen = {n["url"].removeprefix(fixture_site): n["signed_in"] for n in tree}
        assert seen["/private/home.html"] and seen["/private/settings/billing.html"] and seen["/private/settings/profile.html"]
        assert seen["/signin.html"] is False
        for page in (await get(f"/api/projects/{pid}/pages?limit=100")).json()["items"]:
            await get(f"/api/pages/{page['id']}")

        assert (await c.post(f"/api/projects/{pid}/test-cases/generate", json={})).status_code == 200
        cases = (await get(f"/api/projects/{pid}/test-cases?limit=100")).json()["items"]
        archive = next(t for t in cases if "Archive everything" in t["title"])
        assert not archive["enabled"], "a button behind the login must not be pressed unless the owner enables it"

        r = await c.post(f"/api/projects/{pid}/runs", json={})
        run = await wait_for(c, f"/api/runs/{r.json()['id']}")
        assert run["status"] == "completed", run
        assert run["passed"] > 0 and run["failed"] > 0
        await get(f"/api/runs/{run['id']}")
        executions = (await get(f"/api/runs/{run['id']}/executions?limit=100")).json()["items"]
        billing = next(e for e in executions if e["test_title"].startswith("Page loads cleanly: Billing"))
        assert billing["status"] == "failed" and "[redacted]" in billing["error_message"], billing["error_message"]
        for bug in (await get("/api/bugs?limit=100")).json()["items"]:
            await get(f"/api/bugs/{bug['id']}")
        for kind in ("html", "json", "junit.xml", "spec.ts"):
            await get(f"/api/runs/{run['id']}/report.{kind}")
        assert "storageState" in (await get(f"/api/projects/{pid}/report.spec.ts")).text
        assert "test(" in (await get(f"/api/test-cases/{cases[0]['id']}/playwright")).text
        for url in (f"/api/runs/{run['id']}/report.xlsx", f"/api/projects/{pid}/report.xlsx"):
            r = await c.get(url)
            assert r.status_code == 200 and r.headers["content-disposition"].endswith('.xlsx"')
            z = zipfile.ZipFile(io.BytesIO(r.content))
            outputs += [z.read(n).decode("utf-8", "replace") for n in z.namelist()]

        stats = (await get(f"/api/projects/{pid}/analytics")).json()
        sections = {s["name"]: s for s in stats["sections"]}
        assert sections["Private"]["failed"] >= 1 and stats["signed_in_pages"] >= 3
        assert sum(s["cases"] for s in sections.values()) == stats["totals"]["cases"] == len(cases)

        for text in outputs:
            assert AUTH_VALUE not in text
        database = settings.database_url.split("///")[1]
        assert AUTH_VALUE.encode() not in Path(database).read_bytes()
        assert all(AUTH_VALUE.encode() not in p.read_bytes() for p in (settings.storage_dir / "sessions").iterdir())

        # Without the login, signed-in tests are skipped, never run against the sign-in page.
        assert (await c.delete(login)).json()["saved"] is False
        r = await c.post(f"/api/projects/{pid}/runs", json={"test_case_ids": [t["id"] for t in cases if t["title"].startswith("Page loads cleanly: Billing")]})
        again = await wait_for(c, f"/api/runs/{r.json()['id']}")
        only = (await c.get(f"/api/runs/{again['id']}/executions")).json()["items"]
        assert [e["status"] for e in only] == ["skipped"]
