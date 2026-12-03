"""API tokens: creation, verification, and the identity a verified token acts as.

Token format: `tp_<12 hex key id>_<43 url-safe characters>`. The key id is not secret: it is shown in the UI and used
to find the row. The rest is 256 bits from `secrets`. Only sha256(token) is stored. A slow password hash would add
nothing here: the input is 256 random bits, not a human-chosen password, so there is nothing to brute-force.
"""

import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request
from sqlalchemy import select, update

from app import audit, ratelimit
from app.config import settings
from app.db import SessionLocal
from app.models import ApiToken
from app.scopes import ROUTE_SCOPES, SESSION_ONLY

PREFIX = "tp_"
_FORMAT = re.compile(r"^tp_([0-9a-f]{12})_([A-Za-z0-9_-]{43})$")
DEFAULT_LIFETIME_DAYS = 90
MAX_ACTIVE_TOKENS = 50
FAILURE_WINDOW = 300.0
LAST_USED_EVERY = 60.0  # seconds between last_used_at writes for one token
_last_written: dict[int, float] = {}


class Actor(str):
    """The caller. It *is* the owner's user id (so every existing ownership check keeps working) and also carries
    what a token restricts: `scopes` (None for a signed-in person, who may do anything their account may) and
    `project_id` (internal id of the one project a token is bound to, or None)."""

    scopes: frozenset[str] | None
    project_id: int | None
    token_id: int | None

    def __new__(cls, user_id: str, scopes: frozenset[str] | None = None, project_id: int | None = None, token_id: int | None = None):
        self = super().__new__(cls, user_id)
        self.scopes, self.project_id, self.token_id = scopes, project_id, token_id
        return self

    @property
    def uid(self) -> str:
        """The plain `str` id, for binding into SQL."""
        return str.__str__(self)

    @property
    def is_token(self) -> bool:
        return self.token_id is not None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_secret() -> tuple[str, str, str]:
    """(full token, key id, hash). The full token exists only in the response that creates it."""
    key_id = secrets.token_hex(6)
    token = f"{PREFIX}{key_id}_{secrets.token_urlsafe(32)}"
    return token, key_id, hash_token(token)


def status_of(t: ApiToken, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    if t.revoked_at is not None:
        return "revoked"
    if t.expires_at is not None and aware(t.expires_at) <= now:
        return "expired"
    return "active"


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite returns naive datetimes


def client_ip(request: Request) -> str:
    if settings.trust_forwarded_for and (fwd := request.headers.get("x-forwarded-for")):
        return fwd.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


def _fail(request: Request, reason: str, key_id: str | None = None, status: int = 401, detail: str = "Invalid or expired API token") -> HTTPException:
    ratelimit.failures.record(client_ip(request), FAILURE_WINDOW)
    audit.event("token.auth_failed", reason=reason, key_id=key_id, ip=client_ip(request), path=request.url.path, method=request.method)
    return HTTPException(status, detail, headers={"WWW-Authenticate": "Bearer"})


async def authenticate(raw: str, request: Request) -> Actor:
    """The identity behind a bearer token, or an HTTPException. Never logs or echoes the token."""
    ip = client_ip(request)
    if ratelimit.failures.count(ip, FAILURE_WINDOW) >= settings.token_failures_per_window:
        audit.event("token.auth_throttled", ip=ip, path=request.url.path)
        raise HTTPException(429, "Too many failed attempts. Try again in a few minutes.", headers={"Retry-After": "300"})
    m = _FORMAT.match(raw)
    key_id = m.group(1) if m else None
    async with SessionLocal() as db:
        row = await db.scalar(select(ApiToken).where(ApiToken.key_id == key_id)) if key_id else None
        # Compare against *something* even when no row matched, so a wrong key id costs the same time as a wrong secret.
        expected = row.token_hash if row else hash_token("tp_unknown")
        match = hmac.compare_digest(hash_token(raw), expected)
        if not m or row is None or not match:
            raise _fail(request, "malformed" if not m else "unknown_or_wrong", key_id)
        # From here on the caller has proved they hold the secret, so saying what is wrong with it leaks nothing.
        state = status_of(row)
        if state != "active":
            raise _fail(request, state, key_id, detail=f"This API token has been {state}" if state == "revoked" else "This API token has expired")
        if not ratelimit.usage.hit(f"token:{row.id}", settings.token_requests_per_minute, 60.0):
            audit.event("token.rate_limited", key_id=key_id, ip=ip)
            raise HTTPException(429, "API token rate limit exceeded", headers={"Retry-After": "60"})
        actor = Actor(row.owner_id, frozenset(row.scopes), row.project_id, row.id)
        if time.monotonic() - _last_written.get(row.id, -1e9) > LAST_USED_EVERY:
            _last_written[row.id] = time.monotonic()
            await db.execute(update(ApiToken).where(ApiToken.id == row.id).values(last_used_at=datetime.now(UTC)))
            await db.commit()
            audit.event("token.used", key_id=key_id, ip=ip, owner=row.owner_id)
    return actor


def enforce_scope(actor: Actor, request: Request) -> None:
    """Refuse a token that lacks the scope the matched endpoint needs. Unlisted endpoints are refused (fail closed)."""
    if actor.scopes is None:
        return
    route = request.scope.get("route")
    need = ROUTE_SCOPES.get((request.method.upper(), getattr(route, "path", request.url.path)))
    ok = need is not None and need != SESSION_ONLY and any(s in actor.scopes for s in ((need,) if isinstance(need, str) else need))
    if not ok:
        wanted = "a signed-in session" if need == SESSION_ONLY else ("/".join((need,) if isinstance(need, str) else need) if need else "an endpoint that tokens may not use")
        audit.event("token.scope_denied", token_id=actor.token_id, path=getattr(route, "path", request.url.path), method=request.method)
        raise HTTPException(403, f"This API token cannot do that: it needs {wanted}")


@dataclass(frozen=True)
class Lifetime:
    days: int | None = DEFAULT_LIFETIME_DAYS

    def expires(self) -> datetime | None:
        return datetime.now(UTC) + timedelta(days=self.days) if self.days else None
