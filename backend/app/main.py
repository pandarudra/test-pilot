import errno
import hashlib
import logging
from contextlib import asynccontextmanager
from email.utils import formatdate, parsedate_to_datetime

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import DBAPIError

from app import jobs, login_session
from app.api import bugs, exports, login, meta, projects, runs, tokens
from app.api.deps import DB, User, owned
from app.config import settings
from app.models import Exploration, TestRun

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not settings.internal_auth_secret:
        raise RuntimeError("INTERNAL_AUTH_SECRET is not set. Put the same value in backend/.env and frontend/.env.local.")
    await jobs.mark_interrupted()
    yield
    await jobs.shutdown()
    await login_session.close_all()


app = FastAPI(title="TestPilot AI", version="0.1.0", lifespan=lifespan)
# Compress JSON and HTML above 1 KB. Never the live-progress stream (compression would buffer it), and
# not images or PDFs, which are already compressed. Added first so CORS still wraps the compressed response.
app.add_middleware(
    GZipMiddleware,
    minimum_size=1000,
    compresslevel=5,
    exclude_content_types=("text/event-stream", "image/png", "image/jpeg", "image/webp", "application/pdf",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)
_NETWORK_DOWN = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ECONNREFUSED, errno.ETIMEDOUT, errno.ECONNRESET}


@app.exception_handler(OSError)
@app.exception_handler(DBAPIError)
async def database_unreachable(_: Request, exc: Exception) -> JSONResponse:
    """A database we cannot reach is an outage to explain, not a 500 with a traceback."""
    cause = exc.orig if isinstance(exc, DBAPIError) else exc
    code = getattr(cause, "errno", None)
    if isinstance(exc, DBAPIError) or code in _NETWORK_DOWN:
        log.warning("database unavailable: %s", exc)
        hint = ""
        if code == errno.ENETUNREACH:
            hint = (" This computer has no route to the database host. Supabase's direct host (db.<project>.supabase.co) is"
                    " IPv6-only: use the Session pooler connection string (IPv4) in DATABASE_URL, or a network with IPv6.")
        return JSONResponse({"detail": f"Cannot reach the database.{hint}"}, status_code=503)
    raise exc


for r in (meta.public, meta.router, projects.router, runs.router, bugs.router, tokens.router, exports.router, login.router):
    app.include_router(r)

settings.storage_dir.mkdir(parents=True, exist_ok=True)


@app.get("/evidence/{path:path}", include_in_schema=False)
async def evidence(path: str, request: Request, db: DB, user: User):
    """Screenshots and reports, served only to the owner of the run or exploration they belong to."""
    root = settings.storage_dir.resolve()
    file = (root / path).resolve()
    if not file.is_relative_to(root) or not file.is_file():
        raise HTTPException(404, "Not found")
    kind, _, rest = path.partition("/")
    owner_id = rest.split("/")[0]
    if kind == "reports":  # reports/run-<id>.html|pdf
        owner_id = owner_id.removeprefix("run-").split(".")[0]
    model = {"explorations": Exploration, "runs": TestRun, "reports": TestRun}.get(kind)
    if model is None or not owner_id.isdigit():
        raise HTTPException(404, "Not found")
    await owned(db, model, int(owner_id), user)
    # Screenshots belong to one run or exploration and never change, so the browser may keep them for good.
    # Reports are regenerated: always revalidate (FileResponse supplies ETag/Last-Modified, so that is a cheap 304).
    cache = "private, no-cache" if kind == "reports" else "private, max-age=31536000, immutable"
    stat = file.stat()
    etag = f'"{hashlib.md5(f"{stat.st_mtime}-{stat.st_size}".encode(), usedforsecurity=False).hexdigest()}"'
    last_modified = formatdate(stat.st_mtime, usegmt=True)
    headers = {"Cache-Control": cache, "ETag": etag, "Last-Modified": last_modified}
    if _not_modified(request, etag, stat.st_mtime):
        return Response(status_code=304, headers=headers)
    return FileResponse(file, headers=headers, stat_result=stat)


def _not_modified(request: Request, etag: str, mtime: float) -> bool:
    """RFC 9110 conditional GET: If-None-Match wins; otherwise If-Modified-Since."""
    if none_match := request.headers.get("if-none-match"):
        return etag in {t.strip().removeprefix("W/") for t in none_match.split(",")} or none_match.strip() == "*"
    if since := request.headers.get("if-modified-since"):
        try:
            return int(mtime) <= parsedate_to_datetime(since).timestamp()
        except (TypeError, ValueError):
            return False
    return False
