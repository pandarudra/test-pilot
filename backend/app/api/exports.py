"""Section analytics, the Excel workbook and Playwright code."""

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import load_only

from app import audit, metrics
from app.api.deps import DB, User, owned, owned_project
from app.auth import current_user
from app.models import (
    Bug,
    DiscoveredPage,
    Exploration,
    JobStatus,
    Project,
    TestCase,
    TestExecution,
    TestRun,
)
from app.reports import playwright, workbook
from app.schemas import Analytics, RunPoint, SiteNode

router = APIRouter(prefix="/api", tags=["Analytics and exports"], dependencies=[Depends(current_user)])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FINISHED = (JobStatus.completed, JobStatus.cancelled, JobStatus.timed_out)


def _attachment(name: str) -> dict[str, str]:
    return {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"}


async def _cases(db, project_id: int) -> list[TestCase]:
    return list(await db.scalars(select(TestCase).where(TestCase.project_id == project_id).order_by(TestCase.id)))


async def _bugs(db, project_id: int) -> list[Bug]:
    return list(await db.scalars(select(Bug).where(Bug.project_id == project_id).order_by(Bug.id)))


@router.get("/explorations/{exploration_id}/tree", response_model=list[SiteNode])
async def site_tree(exploration_id: int, db: DB, user: User):
    """Every page of an exploration, light enough to fetch while it runs; the UI arranges them by address."""
    await owned(db, Exploration, exploration_id, user)
    columns = load_only(DiscoveredPage.id, DiscoveredPage.url, DiscoveredPage.title, DiscoveredPage.http_status, DiscoveredPage.depth, DiscoveredPage.counts)
    rows = await db.scalars(select(DiscoveredPage).options(columns).where(DiscoveredPage.exploration_id == exploration_id).order_by(DiscoveredPage.id).limit(5000))
    return [SiteNode(id=p.id, url=p.url, title=p.title, http_status=p.http_status, depth=p.depth, signed_in=bool((p.counts or {}).get("authenticated"))) for p in rows]


@router.get("/projects/{project_id}/analytics", response_model=Analytics)
async def analytics(project_id: str, db: DB, user: User):
    project = await owned_project(db, project_id, user)
    cases = await _cases(db, project.id)
    data = metrics.summarize(cases, {c.id: c.last_status for c in cases}, await _bugs(db, project.id))
    runs = list(await db.scalars(select(TestRun).where(TestRun.project_id == project.id, TestRun.status.in_(FINISHED)).order_by(TestRun.id.desc()).limit(12)))
    latest = select(DiscoveredPage.exploration_id).where(DiscoveredPage.project_id == project.id).order_by(DiscoveredPage.exploration_id.desc()).limit(1)
    counts = list(await db.scalars(select(DiscoveredPage.counts).where(DiscoveredPage.exploration_id == latest.scalar_subquery())))
    return Analytics(
        **data, pages=len(counts), signed_in_pages=sum(1 for c in counts if (c or {}).get("authenticated")),
        runs=[RunPoint.model_validate(r, from_attributes=True) for r in reversed(runs)],
    )


async def _workbook(db, project: Project, run: TestRun | None, user) -> Response:
    executions = list(await db.scalars(select(TestExecution).where(TestExecution.run_id == run.id).order_by(TestExecution.id))) if run else []
    body = workbook.build(project, await _cases(db, project.id), run, executions, await _bugs(db, project.id))
    audit.event("report.exported", run=run and run.id, format="xlsx", actor=getattr(user, "uid", user), via="token" if getattr(user, "is_token", False) else "session")
    name = f"testpilot-run-{run.id}.xlsx" if run else "testpilot-test-sheet.xlsx"
    return Response(body, media_type=XLSX, headers=_attachment(name))


@router.get("/projects/{project_id}/report.xlsx", response_class=Response)
async def project_workbook(project_id: str, db: DB, user: User):
    """The test sheet: every test case, with the results of the latest finished run if there is one."""
    project = await owned_project(db, project_id, user)
    run = await db.scalar(select(TestRun).where(TestRun.project_id == project.id, TestRun.status.in_(FINISHED)).order_by(TestRun.id.desc()).limit(1))
    return await _workbook(db, project, run, user)


@router.get("/runs/{run_id}/report.xlsx", response_class=Response)
async def run_workbook(run_id: int, db: DB, user: User):
    run = await owned(db, TestRun, run_id, user)
    return await _workbook(db, await db.get(Project, run.project_id), run, user)


@router.get("/projects/{project_id}/report.spec.ts", response_class=PlainTextResponse)
async def project_spec(project_id: str, db: DB, user: User):
    project = await owned_project(db, project_id, user)
    body = playwright.spec(await _cases(db, project.id), project.base_url, f"{project.name}: all test cases")
    return PlainTextResponse(body, headers=_attachment("testpilot.spec.ts"))


@router.get("/runs/{run_id}/report.spec.ts", response_class=PlainTextResponse)
async def run_spec(run_id: int, db: DB, user: User):
    run = await owned(db, TestRun, run_id, user)
    project = await db.get(Project, run.project_id)
    ids = select(TestExecution.test_case_id).where(TestExecution.run_id == run_id)
    cases = list(await db.scalars(select(TestCase).where(TestCase.id.in_(ids)).order_by(TestCase.id)))
    return PlainTextResponse(playwright.spec(cases, project.base_url, f"{project.name}: run {run_id}"), headers=_attachment(f"testpilot-run-{run_id}.spec.ts"))


@router.get("/test-cases/{test_case_id}/playwright", response_class=PlainTextResponse)
async def case_spec(test_case_id: int, db: DB, user: User):
    case = await owned(db, TestCase, test_case_id, user)
    project = await db.get(Project, case.project_id)
    return PlainTextResponse(playwright.spec([case], project.base_url, f"{case.key} {case.title}"), headers={"Cache-Control": "private, no-store"})
