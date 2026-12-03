"""Who is calling.

Users sign in with Better Auth in the Next.js app. The browser never talks to this API
directly: Next validates the session, then forwards the request with a signed header
`x-testpilot-auth: <unix-ts>.<base64url(user id)>.<hmac-sha256>`. This module only trusts
that header (shared secret INTERNAL_AUTH_SECRET, 60 s freshness), so the API stays safe
even if it is reachable from the network.

Machines (CI) send `Authorization: Bearer tp_...` instead; see tokens.py and docs/API_TOKENS.md.
"""

import base64
import hashlib
import hmac
import time
from typing import Annotated

from fastapi import Header, HTTPException, Request

from app.config import settings

HEADER = "x-testpilot-auth"
MAX_AGE_SECONDS = 60


def _mac(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def sign(user_id: str, secret: str | None = None, now: float | None = None) -> str:
    """Counterpart of the Next.js gateway; used by tests and scripts."""
    ts = str(int(now if now is not None else time.time()))
    uid = base64.urlsafe_b64encode(user_id.encode()).decode().rstrip("=")
    payload = f"{ts}.{uid}"
    return f"{payload}.{_mac(secret or settings.internal_auth_secret, payload)}"


def verify(value: str | None, secret: str | None = None, now: float | None = None) -> str | None:
    """The user id if the header is genuine and fresh, else None."""
    secret = secret or settings.internal_auth_secret
    if not value or not secret:
        return None
    try:
        ts, uid, mac = value.split(".")
        payload = f"{ts}.{uid}"
        if not hmac.compare_digest(mac, _mac(secret, payload)):
            return None
        if abs((now if now is not None else time.time()) - int(ts)) > MAX_AGE_SECONDS:
            return None
        return base64.urlsafe_b64decode(uid + "=" * (-len(uid) % 4)).decode() or None
    except (ValueError, UnicodeDecodeError):
        return None


async def current_user(
    request: Request,
    x_testpilot_auth: Annotated[str | None, Header(alias=HEADER)] = None,
    authorization: Annotated[str | None, Header()] = None,
):
    """A signed-in person (the web app's signed header) or an API token (`Authorization: Bearer tp_...`).
    Returns a `tokens.Actor`: the owner's user id plus whatever restrictions a token carries."""
    from app import tokens  # local: tokens imports the database layer

    user = verify(x_testpilot_auth)
    if user is not None:
        return tokens.Actor(user)
    if authorization and authorization[:7].lower() == "bearer ":
        actor = await tokens.authenticate(authorization[7:].strip(), request)
        tokens.enforce_scope(actor, request)
        return actor
    raise HTTPException(401, "Not signed in")
