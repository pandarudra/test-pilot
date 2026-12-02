"""Paged lists, compression and caching. No browser needed: rows are seeded straight into the database."""

import json

import pytest
from sqlalchemy import event, select

from app.config import settings
from app.db import SessionLocal, engine
from app.explorer.crawler import page_counts
from app.main import app, lifespan
from app.models import (
    Bug,
    BugCategory,
    DiscoveredPage,
    ExecutionStatus,
    Exploration,
    JobStatus,
    Priority,
    Project,
    TestCase,
    TestCategory,
    TestExecution,
    TestRun,
)
from tests.conftest import make_client

pytestmark = pytest.mark.anyio


@pytest.fixture
async def api(db_ready):
    async with lifespan(app):
        yield


async def _project(client, name="P") -> str:
    r = await client.post("/api/projects", json={"name": name, "base_url": "http://127.0.0.1:9/", "authorized": True})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _internal(public_id: str) -> int:
    async with SessionLocal() as db:
        return await db.scalar(select(Project.id).where(Project.public_id == public_id))


# ---------- paging ----------

async def test_projects_page_slice_total_search_and_limits(api):
    async with make_client("alice") as c, make_client("bob") as bob:
        ids = [await _project(c, f"Site {i:02d}") for i in range(23)]
        await _project(bob, "Bob's")

        first = (await c.get("/api/projects", params={"limit": 10})).json()
        assert first["total"] == 23 and first["limit"] == 10 and first["offset"] == 0 and len(first["items"]) == 10
        second = (await c.get("/api/projects", params={"limit": 10, "offset": 10})).json()
        last = (await c.get("/api/projects", params={"limit": 10, "offset": 20})).json()
        assert len(second["items"]) == 10 and len(last["items"]) == 3
        seen = [p["id"] for p in first["items"] + second["items"] + last["items"]]
        assert len(set(seen)) == 23 and set(seen) == set(ids), "pages are disjoint and complete, newest first"
        assert seen[0] == ids[-1]
        assert (await c.get("/api/projects", params={"offset": 500})).json()["items"] == []

        found = (await c.get("/api/projects", params={"search": "site 1"})).json()
        assert found["total"] == 10 and all("Site 1" in p["name"] for p in found["items"])  # Site 10..19, case-insensitive
        assert (await bob.get("/api/projects")).json()["total"] == 1  # nobody else's rows are counted

        for bad in ({"limit": 0}, {"limit": 101}, {"limit": -5}, {"offset": -1}, {"limit": "x"}):
            assert (await c.get("/api/projects", params=bad)).status_code == 422, bad


async def test_test_cases_filter_search_and_project_wide_totals(api):
    async with make_client("alice") as c, make_client("bob") as bob:
        pid = await _project(c)
        internal = await _internal(pid)
        cats = [TestCategory.navigation, TestCategory.form, TestCategory.responsive]
        async with SessionLocal() as db:
            for i in range(30):
                db.add(TestCase(project_id=internal, key=f"TC-{i + 1:03d}", title=f"Check {i} {'login' if i % 10 == 0 else ''}".strip(),
                                category=cats[i % 3], priority=Priority.medium, start_url="http://x/", steps=[],
                                source="ai" if i < 4 else "rule", enabled=i % 5 != 0))
            await db.commit()

        page = (await c.get(f"/api/projects/{pid}/test-cases", params={"limit": 12, "offset": 24})).json()
        assert page["total"] == 30 and len(page["items"]) == 6
        assert page["enabled_total"] == 24 and page["categories"] == ["form", "navigation", "responsive"]

        form = (await c.get(f"/api/projects/{pid}/test-cases", params={"category": "form"})).json()
        assert form["total"] == 10 and {t["category"] for t in form["items"]} == {"form"}
        assert form["enabled_total"] == 24, "the enabled count and category menu ignore the filters"
        assert (await c.get(f"/api/projects/{pid}/test-cases", params={"source": "ai"})).json()["total"] == 4
        assert (await c.get(f"/api/projects/{pid}/test-cases", params={"search": "login"})).json()["total"] == 3
        assert (await c.get(f"/api/projects/{pid}/test-cases", params={"search": "tc-030"})).json()["total"] == 1  # by key too
        assert (await bob.get(f"/api/projects/{pid}/test-cases")).status_code == 404


async def test_run_results_are_paged_filterable_and_owned(api):
    async with make_client("alice") as c, make_client("bob") as bob:
        pid = await _project(c)
        internal = await _internal(pid)
        async with SessionLocal() as db:
            run = TestRun(project_id=internal, status=JobStatus.completed, log=[], total=60)
            other = TestRun(project_id=internal, status=JobStatus.running, log=[])
            db.add_all([run, other])
            await db.flush()
            for i in range(60):
                status = [ExecutionStatus.passed, ExecutionStatus.failed, ExecutionStatus.error][i % 3]
                db.add(TestExecution(run_id=run.id, test_key=f"TC-{i:03d}", test_title=f"t{i}", status=status))
            await db.commit()
            run_id = run.id

        detail = (await c.get(f"/api/runs/{run_id}")).json()
        assert "executions" not in detail, "a run no longer embeds every result"

        p1 = (await c.get(f"/api/runs/{run_id}/executions", params={"limit": 25})).json()
        p3 = (await c.get(f"/api/runs/{run_id}/executions", params={"limit": 25, "offset": 50})).json()
        assert p1["total"] == 60 and len(p1["items"]) == 25 and len(p3["items"]) == 10
        assert [e["test_key"] for e in p1["items"]][:2] == ["TC-000", "TC-001"], "stable order"
        failed = (await c.get(f"/api/runs/{run_id}/executions", params={"status": "failed", "limit": 100})).json()
        assert failed["total"] == 20 and {e["status"] for e in failed["items"]} == {"failed"}
        assert (await c.get(f"/api/runs/{run_id}/executions", params={"status": "nonsense"})).status_code == 422
        assert (await bob.get(f"/api/runs/{run_id}/executions")).status_code == 404

        finished = (await c.get("/api/runs", params={"finished": True})).json()
        assert [r["id"] for r in finished["items"]] == [run_id] and finished["items"][0]["project_name"] == "P"
        assert (await c.get("/api/runs")).json()["total"] == 2


async def test_bug_list_pages_and_filters_together(api):
    async with make_client("alice") as c:
        pid = await _project(c)
        internal = await _internal(pid)
        async with SessionLocal() as db:
            for i in range(45):
                db.add(Bug(project_id=internal, fingerprint=f"fp{i}", title=f"Bug {i}", category=BugCategory.ui,
                           severity=Priority.high if i % 3 == 0 else Priority.low))
            await db.commit()
        everything = (await c.get("/api/bugs", params={"limit": 20})).json()
        assert everything["total"] == 45 and len(everything["items"]) == 20
        high = (await c.get("/api/bugs", params={"severity": "high", "limit": 10, "offset": 10})).json()
        assert high["total"] == 15 and len(high["items"]) == 5


# ---------- optimizations ----------

async def test_page_list_never_selects_the_heavy_columns(api):
    async with make_client("alice") as c:
        pid = await _project(c)
        internal = await _internal(pid)
        async with SessionLocal() as db:
            exp = Exploration(project_id=internal, status=JobStatus.completed, log=[])
            db.add(exp)
            await db.flush()
            for i in range(5):
                inv = {"links": [{}] * 4, "forms": [{"fields": [{}, {}]}], "buttons": [{}], "inputs": [{}]}
                obs = {"console_errors": ["e"], "failed_requests": [], "a11y_violations": [{}]}
                db.add(DiscoveredPage(project_id=internal, exploration_id=exp.id, url=f"http://x/{i}", normalized_url=f"http://x/{i}",
                                      title=f"Page {i}", accessibility_tree="A" * 30000, links=[{"href": "x"}] * 4,
                                      counts=page_counts(inv, obs)))
            await db.commit()

        statements: list[str] = []
        listener = lambda conn, cur, stmt, *a: statements.append(stmt)
        event.listen(engine.sync_engine, "before_cursor_execute", listener)
        try:
            page = (await c.get(f"/api/projects/{pid}/pages", params={"limit": 3, "search": "page"})).json()
            summary = (await c.get(f"/api/projects/{pid}")).json()
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", listener)

        assert page["total"] == 5 and len(page["items"]) == 3
        assert page["items"][0]["counts"] == {"links": 4, "forms": 1, "buttons": 1, "inputs": 3, "console_errors": 1,
                                              "failed_requests": 0, "a11y_violations": 1}
        assert summary["pages"] == 5
        heavy = [s for s in statements if "FROM discovered_pages" in s and ("accessibility_tree" in s or "links" in s)]
        assert heavy == [], f"list queries loaded heavy columns: {heavy[:1]}"
        assert "accessibility_tree" in json.dumps((await c.get(f"/api/pages/{page['items'][0]['id']}")).json()), "detail still has it"


def test_page_counts_unit():
    counts = page_counts({"links": [1, 2], "forms": [{"fields": [1, 2, 3]}], "buttons": [], "inputs": [1]},
                         {"console_errors": ["x"], "failed_requests": [1, 2], "a11y_violations": []})
    assert counts == {"links": 2, "forms": 1, "buttons": 0, "inputs": 4, "console_errors": 1, "failed_requests": 2, "a11y_violations": 0}


# ---------- compression and caching ----------

async def test_gzip_applies_to_large_json_only(api):
    async with make_client("alice") as c:
        for i in range(15):
            await _project(c, f"A fairly long project name number {i} " * 2)
        big = await c.get("/api/projects", headers={"Accept-Encoding": "gzip"})
        assert big.headers["content-encoding"] == "gzip" and "Accept-Encoding" in big.headers["vary"]
        plain = await c.get("/api/projects", headers={"Accept-Encoding": "identity"})
        assert "content-encoding" not in plain.headers
        assert big.json() == plain.json()
        # num_bytes_downloaded is what crossed the wire; .content is the decoded text.
        assert big.num_bytes_downloaded < plain.num_bytes_downloaded * 0.6, (big.num_bytes_downloaded, plain.num_bytes_downloaded)

        small = await c.get("/health", headers={"Accept-Encoding": "gzip"})
        assert len(small.content) < 1000 and "content-encoding" not in small.headers, "tiny responses are not worth compressing"

        # The live stream must never be compressed (it would sit in a buffer instead of arriving live).
        async with SessionLocal() as db:
            internal = await db.scalar(select(Project.id))
            run = TestRun(project_id=internal, status=JobStatus.completed, log=[])
            db.add(run)
            await db.commit()
            run_id = run.id
        sse = await c.get(f"/api/runs/{run_id}/events", headers={"Accept-Encoding": "gzip"})
        assert sse.headers["content-type"].startswith("text/event-stream")
        assert "content-encoding" not in sse.headers and "no-transform" in sse.headers["cache-control"]


async def test_evidence_files_are_cached_and_revalidated(api):
    async with make_client("alice") as c:
        pid = await _project(c)
        internal = await _internal(pid)
        async with SessionLocal() as db:
            run = TestRun(project_id=internal, log=[])
            db.add(run)
            await db.commit()
            run_id = run.id
        shot = settings.storage_dir / "runs" / str(run_id) / "TC-001.png"
        report = settings.storage_dir / "reports" / f"run-{run_id}.html"
        for f, data in ((shot, b"\x89PNG-data"), (report, b"<html>report</html>")):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)

        r = await c.get(f"/evidence/runs/{run_id}/TC-001.png")
        assert r.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert "content-encoding" not in r.headers, "images are not recompressed"
        etag = r.headers["etag"]
        again = await c.get(f"/evidence/runs/{run_id}/TC-001.png", headers={"If-None-Match": etag})
        assert again.status_code == 304 and again.content == b""

        rep = await c.get(f"/evidence/reports/run-{run_id}.html")
        assert rep.headers["cache-control"] == "private, no-cache"
        assert (await c.get(f"/evidence/reports/run-{run_id}.html", headers={"If-None-Match": rep.headers["etag"]})).status_code == 304
        stale = await c.get(f"/evidence/runs/{run_id}/TC-001.png", headers={"If-None-Match": '"something-else"'})
        assert stale.status_code == 200 and stale.content == b"\x89PNG-data"
        since = await c.get(f"/evidence/runs/{run_id}/TC-001.png", headers={"If-Modified-Since": r.headers["last-modified"]})
        assert since.status_code == 304
