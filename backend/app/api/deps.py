import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import and_, func, literal_column, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user
from app.db import SessionLocal, get_session
from app.models import JobStatus, Project
from app.schemas import Page

DB = Annotated[AsyncSession, Depends(get_session)]
User = Annotated[str, Depends(current_user)]
MAX_PAGE_SIZE = 100
TERMINAL = {JobStatus.completed, JobStatus.failed, JobStatus.cancelled, JobStatus.timed_out}


class Pager:
    """`?limit=&offset=` for every list endpoint (default 25, at most 100)."""

    def __init__(self, limit: int = Query(25, ge=1, le=MAX_PAGE_SIZE), offset: int = Query(0, ge=0)):
        self.limit = limit
        self.offset = offset


Paging = Annotated[Pager, Depends()]


async def fetch_page(db: AsyncSession, stmt, pager: Pager) -> tuple[int, list]:
    """(total matching rows, the rows of this page): a COUNT over the filtered query, then LIMIT/OFFSET."""
    # Count over a constant, not the row: no column (least of all a big JSON one) is read just to be counted.
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).with_only_columns(literal_column("1")).subquery())) or 0
    rows = list((await db.scalars(stmt.limit(pager.limit).offset(pager.offset))).all())
    return total, rows


async def paginate[T](db: AsyncSession, stmt, pager: Pager, schema: type[T]) -> Page[T]:
    total, rows = await fetch_page(db, stmt, pager)
    return Page[schema](items=rows, total=total, limit=pager.limit, offset=pager.offset)  # type: ignore[valid-type]


async def owned[T](db: AsyncSession, model: type[T], obj_id: int, user: str) -> T:
    """Load an object only if its project belongs to `user`. Anything else is a 404, so ids of
    other people's data are indistinguishable from ids that do not exist."""
    obj = await db.get(model, obj_id)
    project_id = obj_id if model is Project else getattr(obj, "project_id", None)
    project = await db.get(Project, project_id) if obj is not None and project_id is not None else None
    if obj is None or project is None or not _mine(project, user):
        raise HTTPException(404, f"{model.__name__} {obj_id} not found")
    return obj


async def owned_project(db: AsyncSession, public_id: str, user: str) -> Project:
    """The caller's project with this public UUID, else 404 (same answer for 'missing' and 'not yours')."""
    project = await db.scalar(select(Project).where(Project.public_id == public_id))
    if project is None or not _mine(project, user):
        raise HTTPException(404, "Project not found")
    return project


def _mine(project: Project, user: str) -> bool:
    """Does this project belong to the caller? A token bound to one project sees only that project."""
    bound = getattr(user, "project_id", None)
    return project.owner_id == getattr(user, "uid", user) and (bound is None or bound == project.id)


def owned_by(user: str):
    """SQL filter for "projects the caller may see". Use it instead of `Project.owner_id == user`."""
    bound = getattr(user, "project_id", None)
    owner = Project.owner_id == getattr(user, "uid", user)
    return owner if bound is None else and_(owner, Project.id == bound)


def my_project_ids(user: str):
    """Subquery of the caller's project ids, for scoping list queries."""
    return select(Project.id).where(owned_by(user))


async def claim_orphans(db: AsyncSession, user: str) -> None:
    """Projects made before sign-in existed have no owner. The first person to sign in and open the
    app inherits them; once any project has an owner this does nothing."""
    if getattr(user, "is_token", False):
        return  # a token never inherits anything
    has_owned = await db.scalar(select(Project.id).where(Project.owner_id.is_not(None)).limit(1))
    if has_owned is None:
        await db.execute(update(Project).where(Project.owner_id.is_(None)).values(owner_id=getattr(user, "uid", user)))
        await db.commit()


def job_events(model: type, job_id: int, schema: type[BaseModel], interval: float = 1.0) -> StreamingResponse:
    """Server-Sent Events: push the job row whenever it changes, until it finishes.

    ponytail: polls the DB once a second per open stream. Fine for a handful of viewers;
    switch to LISTEN/NOTIFY or an in-process pub/sub if many people watch at once.
    """

    async def stream() -> AsyncIterator[str]:
        last = None
        while True:
            async with SessionLocal() as db:
                job = await db.get(model, job_id)
                if job is None:
                    yield "event: error\ndata: {\"detail\": \"not found\"}\n\n"
                    return
                payload = schema.model_validate(job).model_dump_json()
                status = job.status
            if payload != last:
                last = payload
                yield f"data: {payload}\n\n"
            if status in TERMINAL:
                yield f"event: done\ndata: {json.dumps({'status': status})}\n\n"
                return
            await asyncio.sleep(interval)

    return StreamingResponse(
        stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
    )
