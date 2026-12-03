"""Create, list, rotate and revoke API tokens. Signed-in people only: a token can never manage tokens."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from app import audit, tokens
from app.api.deps import DB, owned_project
from app.auth import current_user
from app.models import ApiToken
from app.schemas import TokenCreate, TokenCreated, TokenOut, TokenRotate
from app.scopes import SCOPES


async def session_user(actor: Annotated[tokens.Actor, Depends(current_user)]) -> tokens.Actor:
    if actor.is_token:  # belt and braces: the scope table already refuses these routes to tokens
        raise HTTPException(403, "API tokens cannot manage API tokens")
    return actor


Me = Annotated[tokens.Actor, Depends(session_user)]
router = APIRouter(prefix="/api/tokens", tags=["API tokens"], dependencies=[Depends(session_user)])


def _out(t: ApiToken) -> dict:
    return {
        **{c: getattr(t, c) for c in ("name", "scopes", "created_at", "expires_at", "last_used_at", "revoked_at")},
        "public_id": t.public_id,
        "prefix": f"{tokens.PREFIX}{t.key_id}",
        "project_id": t.project.public_id if t.project else None,
        "project_name": t.project.name if t.project else None,
        "status": tokens.status_of(t),
    }


async def _mine(db, token_id: str, me: tokens.Actor) -> ApiToken:
    """Tenant isolation: somebody else's token is indistinguishable from one that does not exist."""
    t = await db.scalar(select(ApiToken).where(ApiToken.public_id == token_id, ApiToken.owner_id == me.uid))
    if t is None:
        raise HTTPException(404, "Token not found")
    return t


@router.get("/scopes")
async def list_scopes() -> dict[str, str]:
    return SCOPES


@router.get("", response_model=list[TokenOut])
async def list_tokens(db: DB, me: Me):
    rows = await db.scalars(select(ApiToken).where(ApiToken.owner_id == me.uid).order_by(ApiToken.id.desc()))
    return [_out(t) for t in rows]


@router.get("/{token_id}", response_model=TokenOut)
async def get_token(token_id: str, db: DB, me: Me):
    return _out(await _mine(db, token_id, me))


async def _issue(db, me: tokens.Actor, name: str, scopes: list[str], project_id: int | None, expires_at, rotated_from: int | None = None):
    token, key_id, digest = tokens.new_secret()
    row = ApiToken(
        owner_id=me.uid, project_id=project_id, name=name, key_id=key_id, token_hash=digest, scopes=sorted(set(scopes)),
        expires_at=expires_at, rotated_from_id=rotated_from,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row, token


@router.post("", response_model=TokenCreated, status_code=201)
async def create_token(body: TokenCreate, db: DB, me: Me):
    active = await db.scalar(
        select(func.count()).select_from(ApiToken).where(ApiToken.owner_id == me.uid, ApiToken.revoked_at.is_(None))
    )
    if (active or 0) >= tokens.MAX_ACTIVE_TOKENS:
        raise HTTPException(409, f"You already have {tokens.MAX_ACTIVE_TOKENS} tokens. Revoke some first.")
    project = await owned_project(db, body.project_id, me) if body.project_id else None
    expires = datetime.now(UTC) + timedelta(days=body.expires_in_days) if body.expires_in_days else None
    row, token = await _issue(db, me, body.name.strip(), body.scopes, project.id if project else None, expires)
    audit.event("token.created", token_id=row.public_id, key_id=row.key_id, owner=me.uid, scopes=row.scopes, project=body.project_id, expires=expires)
    return {**_out(row), "token": token}


@router.delete("/{token_id}", response_model=TokenOut)
async def revoke_token(token_id: str, db: DB, me: Me):
    t = await _mine(db, token_id, me)
    if t.revoked_at is None:
        t.revoked_at = datetime.now(UTC)
        await db.commit()
        audit.event("token.revoked", token_id=t.public_id, key_id=t.key_id, owner=me.uid)
    return _out(t)


@router.post("/{token_id}/rotate", response_model=TokenCreated, status_code=201)
async def rotate_token(token_id: str, db: DB, me: Me, body: TokenRotate | None = None):
    """Issue a replacement with the same name, scopes and project, and retire the old one (now, or after a grace period)."""
    grace = (body or TokenRotate()).grace_hours
    old = await _mine(db, token_id, me)
    if tokens.status_of(old) != "active":
        raise HTTPException(409, f"Only an active token can be rotated; this one is {tokens.status_of(old)}")
    now = datetime.now(UTC)
    lifetime = (tokens.aware(old.expires_at) - tokens.aware(old.created_at)) if old.expires_at else None
    new, token = await _issue(db, me, old.name, old.scopes, old.project_id, now + lifetime if lifetime else None, rotated_from=old.id)
    if grace:
        deadline = now + timedelta(hours=grace)
        old.expires_at = min(deadline, tokens.aware(old.expires_at)) if old.expires_at else deadline
    else:
        old.revoked_at = now
    await db.commit()
    audit.event("token.rotated", old=old.public_id, new=new.public_id, owner=me.uid, grace_hours=grace)
    return {**_out(new), "token": token}
