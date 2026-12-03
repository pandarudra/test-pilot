"""API tokens: storage, authentication, scopes, tenant isolation, revocation, rotation, throttling, logging."""

import asyncio
import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app import ratelimit, tokens
from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import ApiToken
from app.scopes import ROUTE_SCOPES, SCOPES, SESSION_ONLY
from tests.conftest import make_client

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def clean(db_ready):
    ratelimit.failures.reset()
    ratelimit.usage.reset()
    tokens._last_written.clear()
    yield


def bearer(token: str, ip: str = "10.1.1.1") -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(ip, 5000)), base_url="http://test", timeout=60,
        headers={"Authorization": f"Bearer {token}"},
    )


async def mint(user: str, scopes: list[str], project: str | None = None, **kw) -> dict:
    async with make_client(user) as c:
        r = await c.post("/api/tokens", json={"name": "ci", "scopes": scopes, "project_id": project, **kw})
        assert r.status_code == 201, r.text
        return r.json()


async def make_project(user: str, name: str = "p") -> dict:
    async with make_client(user) as c:
        r = await c.post("/api/projects", json={"name": name, "base_url": "http://127.0.0.1:9/", "authorized": True})
        assert r.status_code == 201, r.text
        return r.json()


ALL = sorted(SCOPES)


# ---------- storage ----------


async def test_the_secret_is_shown_once_and_only_a_hash_is_stored():
    created = await mint("alice", ["runs:read"])
    secret = created["token"]
    assert secret.startswith("tp_") and len(secret) == 3 + 12 + 1 + 43
    assert created["prefix"] == secret[:15] and secret not in json.dumps({k: v for k, v in created.items() if k != "token"})
    async with SessionLocal() as db:
        row = await db.scalar(select(ApiToken))
        stored = {c.name: str(getattr(row, c.name)) for c in ApiToken.__table__.columns}
    assert secret not in " ".join(stored.values())  # nowhere in the row
    assert stored["token_hash"] == tokens.hash_token(secret) and len(stored["token_hash"]) == 64
    async with make_client("alice") as c:
        listed = (await c.get("/api/tokens")).json()
        one = (await c.get(f"/api/tokens/{created['id']}")).json()
    assert "token" not in listed[0] and "token_hash" not in listed[0] and "token" not in one
    assert secret not in json.dumps(listed) and secret not in json.dumps(one)
    assert one["status"] == "active" and one["scopes"] == ["runs:read"] and one["last_used_at"] is None


async def test_every_token_is_unique_and_unguessable_looking():
    made = {tokens.new_secret()[0] for _ in range(500)}
    assert len(made) == 500 and all(tokens._FORMAT.match(t) for t in made)


# ---------- authentication ----------


async def test_a_token_authenticates_and_last_used_is_recorded():
    await make_project("alice")
    t = await mint("alice", ["projects:read"])
    async with bearer(t["token"]) as c:
        r = await c.get("/api/projects")
        assert r.status_code == 200 and r.json()["total"] == 1
    async with make_client("alice") as c:
        assert (await c.get(f"/api/tokens/{t['id']}")).json()["last_used_at"] is not None


async def test_missing_malformed_unknown_and_wrong_secret_are_all_the_same_401(caplog):
    t = await mint("alice", ["projects:read"])
    key = t["token"][3:15]
    wrong = f"tp_{key}_{'A' * 43}"
    unknown = f"tp_{'0' * 12}_{'A' * 43}"
    answers = set()
    for header in (None, "Bearer", "Bearer nonsense", f"Bearer {wrong}", f"Bearer {unknown}", f"Basic {t['token']}", "Bearer tp_short"):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("10.9.9.9", 1)), base_url="http://t") as c:
            r = await c.get("/api/projects", headers={"Authorization": header} if header else {})
            assert r.status_code == 401, header
            answers.add(r.json()["detail"] if header and header.startswith("Bearer") and header != "Bearer" else "x")
        ratelimit.failures.reset()
    assert answers <= {"Invalid or expired API token", "x"}  # no hint which part was wrong
    assert t["token"] not in caplog.text


async def test_revoked_and_expired_tokens_stop_working_immediately():
    t = await mint("alice", ["projects:read"])
    async with bearer(t["token"]) as c:
        assert (await c.get("/api/projects")).status_code == 200
        async with make_client("alice") as owner:
            r = await owner.delete(f"/api/tokens/{t['id']}")
            assert r.status_code == 200 and r.json()["status"] == "revoked"
            assert (await owner.delete(f"/api/tokens/{t['id']}")).status_code == 200  # idempotent
        r = await c.get("/api/projects")
        assert r.status_code == 401 and "revoked" in r.json()["detail"]
    e = await mint("alice", ["projects:read"])
    async with SessionLocal() as db:
        await db.execute(update(ApiToken).where(ApiToken.public_id == e["id"]).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await db.commit()
    async with bearer(e["token"]) as c:
        r = await c.get("/api/projects")
        assert r.status_code == 401 and "expired" in r.json()["detail"]
    async with make_client("alice") as owner:
        assert (await owner.get(f"/api/tokens/{e['id']}")).json()["status"] == "expired"


async def test_expiry_can_be_set_and_is_bounded():
    t = await mint("alice", ["runs:read"], expires_in_days=7)
    exp = datetime.fromisoformat(t["expires_at"])
    assert timedelta(days=6, hours=23) < exp.replace(tzinfo=exp.tzinfo or UTC) - datetime.now(UTC) < timedelta(days=7, minutes=1)
    assert (await mint("alice", ["runs:read"]))["expires_at"] is not None  # default expires
    async with make_client("alice") as c:
        for bad in (0, 366, -1):
            assert (await c.post("/api/tokens", json={"name": "x", "scopes": ["runs:read"], "expires_in_days": bad})).status_code == 422


async def test_creation_is_validated():
    async with make_client("alice") as c:
        for body in (
            {"name": "x", "scopes": []},  # no default scope
            {"name": "x", "scopes": ["admin"]},  # no admin scope exists
            {"name": "x", "scopes": ["runs:read", "*"]},
            {"name": "", "scopes": ["runs:read"]},
            {"name": "x" * 101, "scopes": ["runs:read"]},
            {"name": "x", "scopes": ["runs:read"], "surprise": 1},
        ):
            assert (await c.post("/api/tokens", json=body)).status_code == 422, body
        assert (await c.post("/api/tokens", json={"name": "x", "scopes": ["runs:read"], "project_id": "no-such-project"})).status_code == 404


async def test_a_user_cannot_hold_unlimited_tokens():
    async with make_client("alice") as c:
        for _ in range(tokens.MAX_ACTIVE_TOKENS):
            assert (await c.post("/api/tokens", json={"name": "x", "scopes": ["runs:read"]})).status_code == 201
        assert (await c.post("/api/tokens", json={"name": "x", "scopes": ["runs:read"]})).status_code == 409


# ---------- scopes ----------


async def test_a_token_can_only_do_what_its_scopes_allow():
    p = await make_project("alice")
    t = await mint("alice", ["runs:read"])
    async with bearer(t["token"]) as c:
        assert (await c.get("/api/runs")).status_code == 200
        assert (await c.get(f"/api/projects/{p['id']}/runs")).status_code == 200
        for method, path in (
            ("GET", "/api/projects"), ("GET", "/api/bugs"), ("GET", f"/api/projects/{p['id']}/test-cases"),
            ("POST", f"/api/projects/{p['id']}/runs"), ("POST", "/api/projects"), ("GET", "/api/runs/1/report.html"),
            ("PATCH", "/api/bugs/1"), ("GET", "/api/dashboard"),
        ):
            r = await c.request(method, path, json={} if method != "GET" else None)
            assert r.status_code == 403, (method, path, r.status_code)
            assert "cannot do that" in r.json()["detail"]


async def test_session_only_endpoints_refuse_every_token_even_with_all_scopes():
    p = await make_project("alice")
    t = await mint("alice", ALL)
    async with bearer(t["token"]) as c:
        assert (await c.get("/api/settings")).status_code == 403
        assert (await c.delete(f"/api/projects/{p['id']}")).status_code == 403
        assert (await c.get("/api/tokens")).status_code == 403
        assert (await c.post("/api/tokens", json={"name": "child", "scopes": ["runs:read"]})).status_code == 403  # no minting
        assert (await c.post(f"/api/tokens/{t['id']}/rotate")).status_code == 403  # no extending itself
        assert (await c.delete(f"/api/tokens/{t['id']}")).status_code == 403
    async with make_client("alice") as owner:  # still intact: the project and the token
        assert (await owner.get(f"/api/projects/{p['id']}")).status_code == 200
        assert (await owner.get(f"/api/tokens/{t['id']}")).json()["status"] == "active"


def api_routes() -> set[tuple[str, str]]:
    routes = {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops if path != "/health"}
    return routes | {("GET", "/evidence/{path:path}")}


async def test_every_endpoint_has_a_scope_decision():
    """Fails closed: a new endpoint with no entry is refused to tokens, and this test tells you to decide."""
    assert api_routes() - set(ROUTE_SCOPES) == set()
    assert set(ROUTE_SCOPES) - api_routes() == set(), "stale entries in ROUTE_SCOPES"
    for need in ROUTE_SCOPES.values():
        for s in (need,) if isinstance(need, str) else need:
            assert s == SESSION_ONLY or s in SCOPES


async def test_an_unlisted_endpoint_is_refused_to_tokens(monkeypatch):
    monkeypatch.delitem(ROUTE_SCOPES, ("GET", "/api/runs"))
    t = await mint("alice", ALL)
    async with bearer(t["token"]) as c:
        assert (await c.get("/api/runs")).status_code == 403
    async with make_client("alice") as person:
        assert (await person.get("/api/runs")).status_code == 200  # people are unaffected


async def test_each_scope_opens_exactly_its_endpoints():
    p = await make_project("alice")
    pid = p["id"]
    checks = {  # scope -> (method, path) it must allow
        "projects:read": ("GET", "/api/projects"), "projects:write": ("POST", f"/api/projects/{pid}/explorations"),
        "tests:read": ("GET", f"/api/projects/{pid}/test-cases"), "tests:write": ("POST", f"/api/projects/{pid}/test-cases/generate"),
        "runs:read": ("GET", "/api/runs"), "runs:write": ("POST", "/api/runs/999999/cancel"),
        "bugs:read": ("GET", "/api/bugs"), "bugs:write": ("POST", "/api/bugs/999999/analyze"),
        "reports:read": ("GET", "/api/runs/999999/report.html"),
    }
    assert set(checks) == set(SCOPES)
    for scope, (method, path) in checks.items():
        t = await mint("alice", [scope])
        async with bearer(t["token"]) as c:
            r = await c.request(method, path)
            assert r.status_code != 403 and r.status_code != 401, (scope, r.status_code, r.text[:100])
            others = [s for s in checks if s != scope]
            for other in others:
                m2, p2 = checks[other]
                if checks[other] == (method, path):
                    continue
                assert (await c.request(m2, p2)).status_code == 403, (scope, "must not open", other)


# ---------- tenant isolation ----------


async def test_tokens_see_only_their_owners_data():
    pa, pb = await make_project("alice", "a"), await make_project("bob", "b")
    ta, tb = await mint("alice", ALL), await mint("bob", ALL)
    async with bearer(ta["token"]) as c:
        names = [p["name"] for p in (await c.get("/api/projects")).json()["items"]]
        assert names == ["a"]
        assert (await c.get(f"/api/projects/{pb['id']}")).status_code == 404
        assert (await c.get(f"/api/projects/{pb['id']}/runs")).status_code == 404
        assert (await c.post(f"/api/projects/{pb['id']}/runs", json={})).status_code == 404
        assert (await c.get(f"/api/bugs?project_id={pb['id']}")).json()["total"] == 0
    async with bearer(tb["token"]) as c:
        assert [p["name"] for p in (await c.get("/api/projects")).json()["items"]] == ["b"]
        assert (await c.get(f"/api/projects/{pa['id']}")).status_code == 404


async def test_users_cannot_see_use_revoke_or_rotate_each_others_tokens():
    ta = await mint("alice", ["runs:read"])
    async with make_client("bob") as bob:
        assert (await bob.get("/api/tokens")).json() == []
        assert (await bob.get(f"/api/tokens/{ta['id']}")).status_code == 404
        assert (await bob.delete(f"/api/tokens/{ta['id']}")).status_code == 404
        assert (await bob.post(f"/api/tokens/{ta['id']}/rotate")).status_code == 404
        other = await bob.post("/api/tokens", json={"name": "x", "scopes": ["runs:read"]})
        assert other.json()["prefix"] != ta["prefix"]
    async with bearer(ta["token"]) as c:
        assert (await c.get("/api/runs")).status_code == 200  # untouched by bob's attempts


async def test_a_token_cannot_be_bound_to_somebody_elses_project():
    pb = await make_project("bob")
    async with make_client("alice") as c:
        r = await c.post("/api/tokens", json={"name": "x", "scopes": ["runs:read"], "project_id": pb["id"]})
        assert r.status_code == 404


async def test_a_project_bound_token_sees_and_touches_only_that_project():
    p1, p2 = await make_project("alice", "one"), await make_project("alice", "two")
    t = await mint("alice", ALL, project=p1["id"])
    assert t["project_id"] == p1["id"] and t["project_name"] == "one"
    async with bearer(t["token"]) as c:
        assert [p["name"] for p in (await c.get("/api/projects")).json()["items"]] == ["one"]
        assert (await c.get(f"/api/projects/{p1['id']}")).status_code == 200
        assert (await c.get(f"/api/projects/{p2['id']}")).status_code == 404
        assert (await c.get(f"/api/projects/{p2['id']}/runs")).status_code == 404
        assert (await c.post(f"/api/projects/{p2['id']}/runs", json={})).status_code == 404
        assert (await c.post("/api/projects", json={"name": "n", "base_url": "http://127.0.0.1:9/", "authorized": True})).status_code == 403
        assert (await c.get("/api/dashboard")).json()["projects"] == 1
    async with make_client("alice") as owner:
        assert (await owner.get("/api/projects")).json()["total"] == 2  # the owner still sees both


async def test_deleting_a_project_removes_tokens_bound_to_it():
    p = await make_project("alice")
    t = await mint("alice", ["runs:read"], project=p["id"])
    async with make_client("alice") as c:
        assert (await c.delete(f"/api/projects/{p['id']}")).status_code == 204
        assert (await c.get(f"/api/tokens/{t['id']}")).status_code == 404
    async with bearer(t["token"]) as c:
        assert (await c.get("/api/runs")).status_code == 401


# ---------- rotation ----------


async def test_rotation_replaces_the_secret_and_retires_the_old_one():
    p = await make_project("alice")
    old = await mint("alice", ["runs:read", "reports:read"], project=p["id"])
    async with make_client("alice") as owner:
        r = await owner.post(f"/api/tokens/{old['id']}/rotate")
        assert r.status_code == 201
        new = r.json()
        assert new["token"] != old["token"] and new["scopes"] == old["scopes"] and new["project_id"] == p["id"] and new["name"] == old["name"]
        assert (await owner.get(f"/api/tokens/{old['id']}")).json()["status"] == "revoked"
        assert (await owner.post(f"/api/tokens/{old['id']}/rotate")).status_code == 409  # only active tokens rotate
    async with bearer(old["token"]) as c:
        assert (await c.get("/api/runs")).status_code == 401
    async with bearer(new["token"]) as c:
        assert (await c.get("/api/runs")).status_code == 200


async def test_rotation_with_a_grace_period_keeps_the_old_token_for_a_while():
    old = await mint("alice", ["runs:read"])
    async with make_client("alice") as owner:
        new = (await owner.post(f"/api/tokens/{old['id']}/rotate", json={"grace_hours": 2})).json()
        o = (await owner.get(f"/api/tokens/{old['id']}")).json()
        assert o["status"] == "active"
        assert datetime.fromisoformat(o["expires_at"]).replace(tzinfo=UTC) <= datetime.now(UTC) + timedelta(hours=2, minutes=1)
        assert (await owner.post(f"/api/tokens/{old['id']}/rotate", json={"grace_hours": 73})).status_code == 422
    for secret in (old["token"], new["token"]):
        async with bearer(secret) as c:
            assert (await c.get("/api/runs")).status_code == 200


# ---------- throttling ----------


async def test_repeated_failures_lock_the_address_out_but_not_other_addresses():
    t = await mint("alice", ["runs:read"])
    bad = f"tp_{t['token'][3:15]}_{'B' * 43}"
    async with bearer(bad, ip="203.0.113.7") as c:
        codes = [(await c.get("/api/runs")).status_code for _ in range(settings.token_failures_per_window + 3)]
    assert codes[: settings.token_failures_per_window] == [401] * settings.token_failures_per_window
    assert set(codes[settings.token_failures_per_window :]) == {429}
    async with bearer(t["token"], ip="203.0.113.7") as c:  # even the right token is held back from the guessing address
        r = await c.get("/api/runs")
        assert r.status_code == 429 and r.headers["retry-after"]
    async with bearer(t["token"], ip="198.51.100.1") as c:
        assert (await c.get("/api/runs")).status_code == 200


async def test_forwarded_for_is_ignored_unless_trusted(monkeypatch):
    t = await mint("alice", ["runs:read"])
    bad = f"tp_{t['token'][3:15]}_{'B' * 43}"
    async with bearer(bad, ip="203.0.113.7") as c:
        for i in range(settings.token_failures_per_window):
            assert (await c.get("/api/runs", headers={"X-Forwarded-For": f"1.1.1.{i}"})).status_code == 401  # spoofing does not help
        assert (await c.get("/api/runs")).status_code == 429
    ratelimit.failures.reset()
    monkeypatch.setattr(tokens, "settings", replace(settings, trust_forwarded_for=True))
    async with bearer(bad, ip="203.0.113.7") as c:
        for _ in range(settings.token_failures_per_window):
            await c.get("/api/runs", headers={"X-Forwarded-For": "192.0.2.50"})
        assert (await c.get("/api/runs", headers={"X-Forwarded-For": "192.0.2.51"})).status_code == 401  # different client address


async def test_a_token_is_rate_limited_per_minute(monkeypatch):
    monkeypatch.setattr(tokens, "settings", replace(settings, token_requests_per_minute=5))
    t = await mint("alice", ["runs:read"])
    async with bearer(t["token"]) as c:
        codes = [(await c.get("/api/runs")).status_code for _ in range(8)]
    assert codes == [200] * 5 + [429] * 3


async def test_concurrent_requests_all_succeed_and_are_counted_once():
    await make_project("alice")
    t = await mint("alice", ["projects:read"])
    async with bearer(t["token"]) as c:
        results = await asyncio.gather(*[c.get("/api/projects") for _ in range(60)])
    assert {r.status_code for r in results} == {200}
    async with make_client("alice") as owner:
        assert (await owner.get(f"/api/tokens/{t['id']}")).json()["last_used_at"] is not None


# ---------- logging ----------


async def test_audit_trail_records_events_and_never_the_secret(caplog):
    caplog.set_level(logging.INFO)
    t = await mint("alice", ["runs:read"])
    async with bearer(t["token"]) as c:
        await c.get("/api/runs")
        await c.get("/api/bugs")  # scope denied
    async with bearer(f"tp_{t['token'][3:15]}_{'C' * 43}") as c:
        await c.get("/api/runs")  # failed
    async with make_client("alice") as owner:
        await owner.post(f"/api/tokens/{t['id']}/rotate")
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "testpilot.audit"]
    names = {e["event"] for e in events}
    assert {"token.created", "token.used", "token.scope_denied", "token.auth_failed", "token.rotated"} <= names
    failed = next(e for e in events if e["event"] == "token.auth_failed")
    assert failed["reason"] == "unknown_or_wrong" and failed["key_id"] == t["token"][3:15] and "ip" in failed
    assert t["token"] not in caplog.text and "C" * 43 not in caplog.text and tokens.hash_token(t["token"]) not in caplog.text


async def test_audit_event_redacts_sensitive_keys(caplog):
    from app import audit

    caplog.set_level(logging.INFO, logger="testpilot.audit")
    audit.event("x", token_id=7, token="abc", authorization="Bearer abc", password="p", cookie="c", fine="ok")
    e = json.loads(caplog.records[-1].getMessage())
    assert e["token_id"] == 7  # an id, not a secret: keep it so denials can be traced
    assert e["fine"] == "ok" and all(e[k] == "[redacted]" for k in ("token", "authorization", "password", "cookie"))
    assert audit.safe_url("https://u:pw@host.example:8443/a/b?token=SECRET#frag") == "https://host.example:8443/a/b"


# ---------- the web app's own header is unaffected ----------


async def test_the_signed_header_still_works_and_a_bad_one_does_not_fall_back_to_nothing():
    async with make_client("alice") as c:
        assert (await c.get("/api/projects")).status_code == 200
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", headers={"x-testpilot-auth": "1.2.3"}) as c:
        assert (await c.get("/api/projects")).status_code == 401
