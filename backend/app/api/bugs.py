from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select

from app.ai.analysis import analyze_bug
from app.ai.llm import LLMError
from app.api.deps import DB, Paging, User, my_project_ids, owned, owned_by, paginate
from app.auth import current_user
from app.executor.reliability import CONFIRMED, NEEDS_CLARIFICATION, WORKS_AS_INTENDED
from app.models import Bug, BugCategory, BugStatus, Priority, Project, TestCase
from app.schemas import BugOut, BugPatch, Page

router = APIRouter(prefix="/api/bugs", tags=["Bugs"], dependencies=[Depends(current_user)])


@router.get("", response_model=Page[BugOut])
async def list_bugs(
    db: DB,
    user: User,
    pager: Paging,
    project_id: str | None = Query(default=None, max_length=36),
    severity: Priority | None = None,
    category: BugCategory | None = None,
    status: BugStatus | None = None,
    search: str | None = Query(default=None, max_length=200),
):
    filters = [Bug.project_id.in_(my_project_ids(user))]
    if project_id is not None:
        internal = await db.scalar(select(Project.id).where(Project.public_id == project_id, owned_by(user)))
        filters.append(Bug.project_id == (internal if internal is not None else -1))  # unknown or foreign uuid: no rows
    if severity:
        filters.append(Bug.severity == severity)
    if category:
        filters.append(Bug.category == category)
    if status:
        filters.append(Bug.status == status)
    if search:
        filters.append(Bug.title.ilike(f"%{search}%"))
    return await paginate(db, select(Bug).where(*filters).order_by(Bug.last_seen.desc()), pager, BugOut)


@router.get("/{bug_id}", response_model=BugOut)
async def get_bug(bug_id: int, db: DB, user: User):
    return await owned(db, Bug, bug_id, user)


@router.patch("/{bug_id}", response_model=BugOut)
async def patch_bug(bug_id: int, body: BugPatch, db: DB, user: User):
    bug = await owned(db, Bug, bug_id, user)
    if body.expected_behavior is not None:
        bug.expected_behavior = body.expected_behavior.strip() or None
        # Answering "what should it do?" confirms the owner expects behavior the site does not have: a real bug.
        if body.status is None and bug.status == BugStatus.needs_review and bug.expected_behavior:
            bug.status = BugStatus.open
            bug.classification = CONFIRMED  # the owner said what should happen and the site does not do it
    if body.status is not None:
        bug.status = body.status
        if body.status == BugStatus.ignored and bug.classification == NEEDS_CLARIFICATION:
            bug.classification = WORKS_AS_INTENDED
    await db.commit()
    return bug


@router.post("/{bug_id}/analyze", response_model=BugOut)
async def analyze(bug_id: int, db: DB, user: User):
    bug = await owned(db, Bug, bug_id, user)
    expected = ""
    if bug.test_key:
        expected = await db.scalar(
            select(TestCase.expected_result).where(TestCase.project_id == bug.project_id, TestCase.key == bug.test_key)
        ) or ""
    try:
        bug.ai_analysis = await analyze_bug(bug, expected)
    except LLMError as exc:
        raise HTTPException(503, str(exc)) from exc
    await db.commit()
    return bug
