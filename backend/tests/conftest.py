import os
import shutil
import tempfile
from pathlib import Path

# Settings are read at import time, so configure the environment before importing app.
_tmp = Path(tempfile.mkdtemp(prefix="testpilot-tests-"))
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp / 'test.db'}",
    STORAGE_DIR=str(_tmp / "storage"),
    ALLOW_PRIVATE_TARGETS="true",  # the fixture site runs on 127.0.0.1
    INTERNAL_AUTH_SECRET="test-secret-not-for-production",
    LLM_BASE_URL="",
    LLM_API_KEY="",
    LLM_MODEL="",
    CRAWL_MAX_PAGES="10",
)
if not os.getenv("BROWSER_EXECUTABLE_PATH") and shutil.which("google-chrome"):
    os.environ["BROWSER_EXECUTABLE_PATH"] = shutil.which("google-chrome")  # type: ignore[assignment]

import httpx
import pytest

from tests.fixture_server import serve


@pytest.fixture
def anyio_backend():
    # uvloop, like `uvicorn` in production: a pipe-handling bug only showed up there.
    return "asyncio", {"use_uvloop": True}


@pytest.fixture(scope="session")
def fixture_site():
    server, url = serve()
    yield url
    server.shutdown()


@pytest.fixture
async def db_ready():
    from app.db import Base, engine

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    # Every test has its own event loop; a pooled connection or a pool queue bound to a finished loop breaks the next test.
    await engine.dispose()


class SignedAs(httpx.Auth):
    """Signs every request as `user`, like the Next.js gateway does (the header expires after 60 s)."""

    def __init__(self, user: str):
        self.user = user

    def auth_flow(self, request):
        from app.auth import HEADER, sign

        request.headers[HEADER] = sign(self.user)
        yield request


def make_client(user: str | None = None) -> httpx.AsyncClient:
    from app.main import app

    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=120, auth=SignedAs(user) if user else None
    )
