from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import load_only

from app import jobs, login_session
from app.api.deps import (
    DB,
    Paging,
    User,
    claim_orphans,
    fetch_page,
    job_events,
    owned,
    owned_by,
    owned_project,
    paginate,
)
from app.auth import current_user
from app.explorer.crawler import run_exploration
from app.models import (
    ApiToken,
    Bug,
    BugStatus,
    DiscoveredPage,
    Exploration,
    JobStatus,
    Project,
    TestCase,
    TestRun,
)
from app.planner.service import generate_tests
from app.schemas import (
    ExplorationOut,
    GenerateRequest,
    GenerateResult,
    Page,
    PageOut,
    PageSummary,
    ProjectCreate,
    ProjectOut,
    ProjectSummary,
    TestCaseOut,
    TestCasePage,
    TestCasePatch,
)
from app.security.url_guard import UnsafeURLError, check_url

router = APIRouter(prefix="/api", tags=["Projects"], dependencies=[Depends(current_user)])
ACTIVE = (JobStatus.queued, JobStatus.running)


async def _counts(db, model, project_ids, *where) -> dict[int, int]:
    rows = await db.execute(
        select(model.project_id, func.count()).where(model.project_id.in_(project_ids), *where).group_by(model.project_id)
    )
    return dict(rows.all())


async def _latest_status(db, model, project_ids) -> dict[int, JobStatus]:
    latest = select(model.project_id, func.max(model.id).label("mid")).where(
        model.project_id.in_(project_ids)
    ).group_by(model.project_id).subquery()
    rows = await db.execute(select(model.project_id, model.status).join(latest, model.id == latest.c.mid))
    return dict(rows.all())


async def _page_counts(db, project_ids) -> dict[int, int]:
    """Pages in each project's latest exploration that found any (a COUNT, never the rows)."""
    latest = (
        select(DiscoveredPage.project_id, func.max(DiscoveredPage.exploration_id).label("eid"))
        .where(DiscoveredPage.project_id.in_(project_ids))
        .group_by(DiscoveredPage.project_id)
        .subquery()
    )
    rows = await db.execute(
        select(DiscoveredPage.project_id, func.count())
        .join(latest, and_(DiscoveredPage.project_id == latest.c.project_id, DiscoveredPage.exploration_id == latest.c.eid))
        .group_by(DiscoveredPage.project_id)
    )
    return dict(rows.all())


async def latest_exploration_id(db, project_id: int) -> int | None:
    return await db.scalar(
        select(func.max(DiscoveredPage.exploration_id)).where(DiscoveredPage.project_id == project_id)
    )


async def _summaries(db, projects: list[Project]) -> list[ProjectSummary]:
    ids = [p.id for p in projects]
    if not ids:
        return []
    exp_status = await _latest_status(db, Exploration, ids)
    run_status = await _latest_status(db, TestRun, ids)
    tests = await _counts(db, TestCase, ids)
    runs = await _counts(db, TestRun, ids)
    bugs = await _counts(db, Bug, ids, Bug.status == BugStatus.open)
    page_counts = await _page_counts(db, ids)
    out = []
    for p in projects:
        # Build from ProjectOut: ProjectSummary's count fields share names with Project's relationships.
        out.append(
            ProjectSummary(
                **ProjectOut.model_validate(p).model_dump(),
                pages=page_counts.get(p.id, 0),
                test_cases=tests.get(p.id, 0),
                runs=runs.get(p.id, 0),
                open_bugs=bugs.get(p.id, 0),
                last_exploration_status=exp_status.get(p.id),
                last_run_status=run_status.get(p.id),
            )
        )
    return out


@router.get("/projects", response_model=Page[ProjectSummary])
async def list_projects(db: DB, user: User, pager: Paging, search: str | None = Query(default=None, max_length=200)):
    await claim_orphans(db, user)
    stmt = select(Project).where(owned_by(user))
    if search:
        stmt = stmt.where(or_(Project.name.ilike(f"%{search}%"), Project.base_url.ilike(f"%{search}%")))
    total, rows = await fetch_page(db, stmt.order_by(Project.id.desc()), pager)
    summaries = await _summaries(db, rows)
    return Page[ProjectSummary](items=summaries, total=total, limit=pager.limit, offset=pager.offset)


@router.post("/projects", response_model=ProjectOut, status_code=201)
async def create_project(body: ProjectCreate, db: DB, user: User):
    try:
        await check_url(str(body.base_url))
    except UnsafeURLError as exc:
        raise HTTPException(422, str(exc)) from exc
    if getattr(user, "project_id", None) is not None:
        raise HTTPException(403, "A token bound to one project cannot create projects")
    project = Project(owner_id=getattr(user, "uid", user), name=body.name.strip(), base_url=str(body.base_url), description=body.description)
    db.add(project)
    await db.commit()
    return project


@router.get("/projects/{project_id}", response_model=ProjectSummary)
async def get_project(project_id: str, db: DB, user: User):
    return (await _summaries(db, [await owned_project(db, project_id, user)]))[0]


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(project_id: str, db: DB, user: User):
    project = await owned_project(db, project_id, user)
    for model in (Exploration, TestRun):
        for job_id in await db.scalars(select(model.id).where(model.project_id == project.id, model.status.in_(ACTIVE))):
            jobs.cancel(model, job_id)
    await db.execute(delete(ApiToken).where(ApiToken.project_id == project.id))  # tokens bound to it die with it, on SQLite too
    await db.delete(project)
    await db.commit()
    await login_session.close(project.public_id)
    login_session.forget(project.public_id)


# ---------- explorations ----------


@router.post("/projects/{project_id}/explorations", response_model=ExplorationOut, status_code=202)
async def start_exploration(project_id: str, db: DB, user: User):
    project = await owned_project(db, project_id, user)
    busy = await db.scalar(
        select(Exploration.id).where(Exploration.project_id == project.id, Exploration.status.in_(ACTIVE))
    )
    if busy:
        raise HTTPException(409, f"Exploration {busy} is already running")
    exploration = Exploration(project=project, log=[])
    db.add(exploration)
    await db.commit()
    jobs.start(Exploration, exploration.id, run_exploration)
    return exploration


@router.get("/projects/{project_id}/explorations", response_model=Page[ExplorationOut])
async def list_explorations(project_id: str, db: DB, user: User, pager: Paging):
    project = await owned_project(db, project_id, user)
    stmt = select(Exploration).where(Exploration.project_id == project.id).order_by(Exploration.id.desc())
    return await paginate(db, stmt, pager, ExplorationOut)


@router.get("/explorations/{exploration_id}", response_model=ExplorationOut)
async def get_exploration(exploration_id: int, db: DB, user: User):
    return await owned(db, Exploration, exploration_id, user)


@router.post("/explorations/{exploration_id}/cancel", response_model=ExplorationOut)
async def cancel_exploration(exploration_id: int, db: DB, user: User):
    exploration = await owned(db, Exploration, exploration_id, user)
    if not jobs.cancel(Exploration, exploration_id):
        raise HTTPException(409, f"Exploration is {exploration.status}, not running")
    return exploration


@router.get("/explorations/{exploration_id}/events")
async def exploration_events(exploration_id: int, db: DB, user: User):
    await owned(db, Exploration, exploration_id, user)
    return job_events(Exploration, exploration_id, ExplorationOut)


# ---------- pages ----------


# Everything the list shows, nothing the big JSON columns hold (counts are stored when a page is saved).
_PAGE_LIST_COLUMNS = load_only(
    DiscoveredPage.id,
    DiscoveredPage.url,
    DiscoveredPage.title,
    DiscoveredPage.page_type,
    DiscoveredPage.depth,
    DiscoveredPage.http_status,
    DiscoveredPage.counts,
    DiscoveredPage.discovered_at,
)


@router.get("/projects/{project_id}/pages", response_model=Page[PageSummary])
async def list_pages(
    project_id: str,
    db: DB,
    user: User,
    pager: Paging,
    exploration_id: int | None = None,
    search: str | None = Query(default=None, max_length=200),
):
    project = await owned_project(db, project_id, user)
    exploration_id = exploration_id or await latest_exploration_id(db, project.id)
    if exploration_id is None:
        return Page[PageSummary](items=[], total=0, limit=pager.limit, offset=pager.offset)
    stmt = select(DiscoveredPage).where(DiscoveredPage.project_id == project.id, DiscoveredPage.exploration_id == exploration_id)
    if search:
        like = f"%{search}%"
        stmt = stmt.where(or_(DiscoveredPage.url.ilike(like), DiscoveredPage.title.ilike(like), DiscoveredPage.page_type.ilike(like)))
    total, rows = await fetch_page(db, stmt.options(_PAGE_LIST_COLUMNS).order_by(DiscoveredPage.id), pager)
    return Page[PageSummary](items=rows, total=total, limit=pager.limit, offset=pager.offset)  # type: ignore[arg-type]


@router.get("/pages/{page_id}", response_model=PageOut)
async def get_page(page_id: int, db: DB, user: User):
    return await owned(db, DiscoveredPage, page_id, user)


# ---------- test cases ----------


@router.post("/projects/{project_id}/test-cases/generate", response_model=GenerateResult)
async def generate(project_id: str, body: GenerateRequest, db: DB, user: User):
    project = await owned_project(db, project_id, user)
    try:
        return await generate_tests(db, project, use_ai=body.use_ai, replace=body.replace_existing)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/projects/{project_id}/test-cases", response_model=TestCasePage)
async def list_test_cases(
    project_id: str,
    db: DB,
    user: User,
    pager: Paging,
    category: str | None = None,
    source: str | None = None,
    search: str | None = Query(default=None, max_length=200),
):
    project = await owned_project(db, project_id, user)
    stmt = select(TestCase).where(TestCase.project_id == project.id)
    if category:
        stmt = stmt.where(TestCase.category == category)
    if source:
        stmt = stmt.where(TestCase.source == source)
    if search:
        stmt = stmt.where(or_(TestCase.title.ilike(f"%{search}%"), TestCase.key.ilike(f"%{search}%")))
    total, rows = await fetch_page(db, stmt.order_by(TestCase.id), pager)
    # Totals for the whole project, whatever the filters: the "n of m enabled" label and the category menu.
    enabled_total = await db.scalar(select(func.count()).where(TestCase.project_id == project.id, TestCase.enabled.is_(True))) or 0
    categories = sorted(str(c) for c in await db.scalars(select(TestCase.category).where(TestCase.project_id == project.id).distinct()))
    return TestCasePage(items=rows, total=total, limit=pager.limit, offset=pager.offset, enabled_total=enabled_total, categories=categories)  # type: ignore[arg-type]


@router.get("/test-cases/{test_case_id}", response_model=TestCaseOut)
async def get_test_case(test_case_id: int, db: DB, user: User):
    return await owned(db, TestCase, test_case_id, user)


@router.patch("/test-cases/{test_case_id}", response_model=TestCaseOut)
async def patch_test_case(test_case_id: int, body: TestCasePatch, db: DB, user: User):
    tc = await owned(db, TestCase, test_case_id, user)
    tc.enabled = body.enabled
    await db.commit()
    return tc
