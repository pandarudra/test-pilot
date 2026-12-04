"""End-to-end: real browser (agent-browser + Chrome) against the controlled fixture site.

Flow: create project -> explore -> generate tests -> run -> bugs + evidence -> reports.
Every planted defect in tests/fixture_site must be found; the clean About page must pass.
"""

import asyncio
import shutil

import httpx
import pytest

from app.main import app, lifespan
from tests.conftest import make_client

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(shutil.which("agent-browser") is None, reason="agent-browser CLI not installed"),
]


async def wait_for(client: httpx.AsyncClient, url: str, timeout: float = 300) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        job = (await client.get(url)).json()
        if job["status"] in ("completed", "failed", "cancelled"):
            return job
        assert asyncio.get_running_loop().time() < deadline, f"timed out: {job}"
        await asyncio.sleep(0.5)


@pytest.fixture
async def client(db_ready):
    async with lifespan(app), make_client("e2e-user") as c:
        yield c


async def test_full_qa_flow_finds_planted_defects(client, fixture_site):
    # Authorization is mandatory.
    r = await client.post("/api/projects", json={"name": "x", "base_url": fixture_site + "/", "authorized": False})
    assert r.status_code == 422

    r = await client.post("/api/projects", json={"name": "Fixture", "base_url": fixture_site + "/", "authorized": True})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]

    # Explore
    r = await client.post(f"/api/projects/{pid}/explorations")
    assert r.status_code == 202
    exp = await wait_for(client, f"/api/explorations/{r.json()['id']}")
    assert exp["status"] == "completed", exp
    pages = (await client.get(f"/api/projects/{pid}/pages")).json()["items"]
    paths = {p["url"].removeprefix(fixture_site) for p in pages}
    assert {"/about.html", "/contact.html", "/signup.html", "/wide.html", "/missing-page.html"} <= paths, paths
    contact = next(p for p in pages if p["url"].endswith("/contact.html"))
    detail = (await client.get(f"/api/pages/{contact['id']}")).json()
    assert detail["forms"] and {f["name"] for f in detail["forms"][0]["fields"]} >= {"name", "email", "message"}
    assert "textbox" in detail["accessibility_tree"]
    assert detail["screenshot_url"]
    missing = next((p for p in pages if p["url"].endswith("/missing-page.html")), None)
    assert missing is not None and missing["http_status"] == 404

    # SSE stream of a finished job ends with a done event
    async with client.stream("GET", f"/api/explorations/{exp['id']}/events") as stream:
        body = "".join([chunk async for chunk in stream.aiter_text()])
    assert "event: done" in body

    # Generate (rules only: no LLM in tests)
    r = await client.post(f"/api/projects/{pid}/test-cases/generate", json={"use_ai": False})
    assert r.status_code == 200, r.text
    gen = r.json()
    assert gen["created"] > 10 and gen["ai_generated"] == 0
    tests = (await client.get(f"/api/projects/{pid}/test-cases", params={"limit": 100})).json()["items"]
    categories = {t["category"] for t in tests}
    assert {"navigation", "form", "input_validation", "responsive", "functional", "button"} <= categories
    assert any(not t["enabled"] for t in tests), "real-data submissions must start disabled"

    # Run
    r = await client.post(f"/api/projects/{pid}/runs", json={})
    assert r.status_code == 202, r.text
    run = await wait_for(client, f"/api/runs/{r.json()['id']}", timeout=600)
    assert run["status"] == "completed", run
    run = (await client.get(f"/api/runs/{run['id']}")).json()
    run["executions"] = (await client.get(f"/api/runs/{run['id']}/executions", params={"limit": 100})).json()["items"]
    assert run["passed"] > 0 and run["failed"] > 0
    assert run["passed"] + run["failed"] + run["errored"] + run["needs_review"] == run["total"]
    assert run["needs_review"] == 0, "every fixture button visibly does something: no false 'what should it do?' questions"

    by_title = {e["test_title"]: e for e in run["executions"]}
    about_health = next(e for t, e in by_title.items() if t.startswith("Page loads cleanly: About"))
    assert about_health["status"] == "passed", about_health

    bugs = (await client.get("/api/bugs", params={"project_id": pid, "limit": 100})).json()["items"]
    titles = " | ".join(b["title"] for b in bugs)
    assert any(b["category"] == "navigation" and "404" in b["title"] for b in bugs), titles  # broken link
    assert any(b["category"] == "functional" and "undefinedFunctionCall" in b["title"] for b in bugs), titles  # JS error
    assert any(b["category"] == "network" and "/api/stats" in b["title"] and "500" in b["title"] for b in bugs), titles
    assert any(b["category"] == "ui" and "overflow" in b["title"].lower() and "wide.html" in b["title"] for b in bugs), titles
    assert any(b["category"] == "validation" and "signup" in b["affected_url"] for b in bugs), titles

    # No duplicate bug for the same underlying issue
    assert len({b["title"] for b in bugs}) == len(bugs), titles
    for b in bugs:
        assert b["reproduction_steps"] and b["screenshot_url"], b
        assert b["ai_analysis"] is None  # no LLM configured: nothing invented

    import uuid

    assert all(b["project_id"] == pid for b in bugs), "bugs report the project's uuid"
    assert run["project_id"] == pid and exp["project_id"] == pid, "jobs report the project's uuid"
    uuid.UUID(pid)
    assert all(a["project_id"] == pid for a in (await client.get("/api/dashboard")).json()["recent_activity"])

    shot = await client.get(bugs[0]["screenshot_url"])
    assert shot.status_code == 200 and shot.content[:4] == b"\x89PNG"

    # Re-running the same failure updates the existing bug instead of duplicating it
    js_bug = next(b for b in bugs if "undefinedFunctionCall" in b["title"])
    tc = next(t for t in tests if t["title"].startswith("Page loads cleanly: Sign up"))
    r = await client.post(f"/api/projects/{pid}/runs", json={"test_case_ids": [tc["id"]]})
    await wait_for(client, f"/api/runs/{r.json()['id']}")
    again = (await client.get(f"/api/bugs/{js_bug['id']}")).json()
    assert again["occurrences"] == js_bug["occurrences"] + 1
    assert (await client.get("/api/bugs", params={"project_id": pid})).json()["total"] == len(bugs)

    # Isolation is recorded per run and reported as it was
    from app.security import sandbox

    isolated = (await sandbox.status()).available and sandbox.mode() != "off"
    assert run["os_isolated"] is isolated
    assert (await client.get(f"/api/runs/{run['id']}/report.json")).json()["environment"]["egress"]["os_isolated"] is isolated

    # Reports
    html = await client.get(f"/api/runs/{run['id']}/report.html")
    assert html.status_code == 200 and "undefinedFunctionCall" in html.text and "data:image/png;base64" in html.text
    pdf = await client.get(f"/api/runs/{run['id']}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"

    summary = (await client.get(f"/api/projects/{pid}")).json()
    assert summary["pages"] == len(pages) and summary["open_bugs"] == len(bugs) and summary["runs"] == 2
    assert [p["id"] for p in (await client.get("/api/projects")).json()["items"]] == [pid]
    for path in ("/api/runs", f"/api/projects/{pid}/runs", f"/api/projects/{pid}/explorations", "/api/settings"):
        assert (await client.get(path)).status_code == 200, path

    stats = (await client.get("/api/dashboard")).json()
    assert stats["projects"] == 1 and stats["open_bugs"] == len(bugs) and stats["failed"] > 0


async def test_run_can_be_cancelled(client, fixture_site):
    pid = (await client.post("/api/projects", json={"name": "C", "base_url": fixture_site + "/", "authorized": True})).json()["id"]
    exp = (await client.post(f"/api/projects/{pid}/explorations")).json()
    await wait_for(client, f"/api/explorations/{exp['id']}")
    await client.post(f"/api/projects/{pid}/test-cases/generate", json={"use_ai": False})
    run = (await client.post(f"/api/projects/{pid}/runs", json={})).json()
    await asyncio.sleep(3)
    r = await client.post(f"/api/runs/{run['id']}/cancel")
    assert r.status_code == 200
    final = await wait_for(client, f"/api/runs/{run['id']}")
    assert final["status"] == "cancelled"
    assert final["passed"] + final["failed"] + final["errored"] + final["needs_review"] < final["total"]


async def test_private_target_rejected_when_not_allowed(client, monkeypatch):
    from dataclasses import replace

    from app.config import settings

    monkeypatch.setattr("app.security.url_guard.settings", replace(settings, allow_private_targets=False))
    r = await client.post("/api/projects", json={"name": "x", "base_url": "http://127.0.0.1:1/", "authorized": True})
    assert r.status_code == 422 and "non-public" in r.text


def test_no_browser_sessions_left_behind():
    """Runs last in this file: every session TestPilot opened above must be closed."""
    import subprocess

    out = subprocess.run(
        ["agent-browser", "session", "list"], capture_output=True, text=True, timeout=30, check=True
    ).stdout
    assert "tp-" not in out, out
