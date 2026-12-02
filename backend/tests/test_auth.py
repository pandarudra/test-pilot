"""Sign-in boundary: the API trusts only the gateway's signed header and scopes everything to its user."""

import time

import pytest
from sqlalchemy import select

from app.auth import HEADER, sign, verify
from app.config import settings
from app.db import SessionLocal
from app.main import app, lifespan
from app.models import Project, TestRun
from tests.conftest import make_client

pytestmark = pytest.mark.anyio
SECRET = settings.internal_auth_secret


# ---------- the signed header ----------

def test_sign_verify_roundtrip_and_tampering():
    header = sign("user-1")
    assert verify(header) == "user-1"
    ts, uid, mac = header.split(".")
    assert verify(f"{ts}.{uid}.{'0' * len(mac)}") is None  # wrong signature
    assert verify(f"{int(ts) + 1}.{uid}.{mac}") is None  # timestamp changed
    other = sign("admin")
    assert verify(f"{ts}.{other.split('.')[1]}.{mac}") is None  # user swapped
    assert verify(sign("user-1", secret="another-secret")) is None
    for junk in (None, "", "abc", "a.b", "a.b.c.d", "1.2.3"):
        assert verify(junk) is None


def test_header_expires_and_future_dates_are_refused():
    assert verify(sign("u", now=time.time() - 120)) is None
    assert verify(sign("u", now=time.time() + 120)) is None
    assert verify(sign("u", now=time.time() - 30)) == "u"


def test_user_ids_with_odd_characters_survive():
    uid = "a.b/c d:ü"
    assert verify(sign(uid)) == uid


# ---------- the API ----------

@pytest.fixture
async def api(db_ready):
    async with lifespan(app):
        yield


async def test_everything_but_health_requires_the_signed_header(api):
    async with make_client() as anon:
        assert (await anon.get("/health")).status_code == 200
        for path in ("/api/projects", "/api/dashboard", "/api/runs", "/api/bugs", "/api/settings", "/api/projects/1", "/evidence/runs/1/x.png"):
            r = await anon.get(path)
            assert r.status_code == 401, path
        assert (await anon.post("/api/projects", json={})).status_code == 401
        assert (await anon.get("/api/projects", headers={HEADER: "forged.value.here"})).status_code == 401
        assert (await anon.get("/api/projects", headers={HEADER: sign("u", secret="wrong")})).status_code == 401


async def _create(client, name="P"):
    r = await client.post("/api/projects", json={"name": name, "base_url": "http://127.0.0.1:9/", "authorized": True})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_users_only_see_their_own_data(api):
    async with make_client("alice") as alice, make_client("bob") as bob:
        pid = await _create(alice, "Alice's site")
        assert [p["id"] for p in (await alice.get("/api/projects")).json()["items"]] == [pid]

        # Bob sees nothing of it, and cannot probe for it: 404, never 403.
        assert (await bob.get("/api/projects")).json()["items"] == []
        for method, path in (
            ("get", f"/api/projects/{pid}"),
            ("delete", f"/api/projects/{pid}"),
            ("get", f"/api/projects/{pid}/pages"),
            ("get", f"/api/projects/{pid}/test-cases"),
            ("get", f"/api/projects/{pid}/runs"),
            ("get", f"/api/projects/{pid}/explorations"),
            ("post", f"/api/projects/{pid}/explorations"),
            ("post", f"/api/projects/{pid}/runs"),
            ("post", f"/api/projects/{pid}/test-cases/generate"),
        ):
            r = await getattr(bob, method)(path, **({"json": {}} if method == "post" else {}))
            assert r.status_code == 404, (method, path, r.status_code)
        assert (await bob.get("/api/bugs")).json()["total"] == 0
        assert (await bob.get("/api/runs")).json()["items"] == []
        stats = (await bob.get("/api/dashboard")).json()
        assert stats["projects"] == 0 and stats["test_cases"] == 0

        # Alice is unaffected by Bob's failed attempts.
        assert (await alice.get(f"/api/projects/{pid}")).status_code == 200
        assert (await alice.get("/api/dashboard")).json()["projects"] == 1


async def test_evidence_files_are_served_only_to_the_owner(api):
    async with make_client("alice") as alice, make_client("bob") as bob, make_client() as anon:
        pid = await _create(alice)
        async with SessionLocal() as db:
            internal_id = await db.scalar(select(Project.id).where(Project.public_id == pid))
            run = TestRun(project_id=internal_id, log=[])
            db.add(run)
            await db.commit()
            run_id = run.id
        shot = settings.storage_dir / "runs" / str(run_id) / "TC-001.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        shot.write_bytes(b"\x89PNG-secret")
        url = f"/evidence/runs/{run_id}/TC-001.png"

        assert (await alice.get(url)).content == b"\x89PNG-secret"
        assert (await bob.get(url)).status_code == 404
        assert (await anon.get(url)).status_code == 401
        # Path tricks never leave the evidence folder.
        assert (await alice.get("/evidence/../.env")).status_code == 404
        assert (await alice.get("/evidence/runs/%2e%2e/%2e%2e/pyproject.toml")).status_code == 404
        assert (await alice.get("/evidence/other/1/x.png")).status_code == 404


async def test_pre_auth_projects_go_to_the_first_person_in(api):
    async with SessionLocal() as db:
        db.add(Project(owner_id=None, name="Old site", base_url="http://127.0.0.1:9/"))
        await db.commit()
    async with make_client("first") as first, make_client("second") as second:
        assert [p["name"] for p in (await first.get("/api/projects")).json()["items"]] == ["Old site"]
        assert (await second.get("/api/projects")).json()["items"] == []
    async with SessionLocal() as db:
        owners = list(await db.scalars(select(Project.owner_id)))
    assert owners == ["first"]


async def test_project_ids_are_random_uuids_not_counters(api):
    import uuid

    async with make_client("alice") as alice, make_client("bob") as bob:
        a, b = await _create(alice, "one"), await _create(alice, "two")
        for pid in (a, b):
            assert uuid.UUID(pid).version == 4 and pid == str(uuid.UUID(pid))
        assert a != b

        listed = (await alice.get("/api/projects")).json()["items"]
        assert {p["id"] for p in listed} == {a, b}
        assert all(isinstance(p["id"], str) for p in listed)

        # The row counter never works as an address, for the owner or anyone else.
        for counter in ("1", "2"):
            assert (await alice.get(f"/api/projects/{counter}")).status_code == 404
            assert (await bob.get(f"/api/projects/{counter}")).status_code == 404
        assert (await bob.get(f"/api/projects/{a}")).status_code == 404  # right uuid, wrong owner
        assert (await alice.get("/api/projects/not-a-uuid")).status_code == 404

        # Bug filters accept the uuid and treat unknown or foreign ones as "no rows".
        for pid in (a, str(uuid.uuid4())):
            assert (await alice.get("/api/bugs", params={"project_id": pid})).json()["total"] == 0
        assert (await bob.get("/api/bugs", params={"project_id": a})).json()["total"] == 0

        # The dashboard reports uuids too (no integer project ids leak through activity).
        assert (await alice.delete(f"/api/projects/{b}")).status_code == 204
        assert [p["id"] for p in (await alice.get("/api/projects")).json()["items"]] == [a]


async def test_the_api_refuses_to_start_without_the_shared_secret(monkeypatch):
    from dataclasses import replace

    monkeypatch.setattr("app.main.settings", replace(settings, internal_auth_secret=""))
    with pytest.raises(RuntimeError, match="INTERNAL_AUTH_SECRET"):
        async with lifespan(app):
            pass
