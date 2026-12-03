from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, Response
from sqlalchemy import select

from app import audit, jobs
from app.api.deps import (
    DB,
    Paging,
    User,
    job_events,
    my_project_ids,
    owned,
    owned_project,
    paginate,
)
from app.auth import current_user
from app.browser.base import BrowserError
from app.executor.runner import run_tests
from app.models import ExecutionStatus, JobStatus, TestCase, TestExecution, TestRun
from app.reports.export import load_report, to_json, to_junit
from app.reports.service import render_html, render_pdf
from app.schemas import ExecutionOut, Page, RunCreate, RunOut

router = APIRouter(prefix="/api", tags=["Test runs"], dependencies=[Depends(current_user)])


@router.post("/projects/{project_id}/runs", response_model=RunOut, status_code=202)
async def start_run(project_id: str, body: RunCreate, db: DB, user: User):
    project = await owned_project(db, project_id, user)
    busy = await db.scalar(
        select(TestRun.id).where(
            TestRun.project_id == project.id, TestRun.status.in_([JobStatus.queued, JobStatus.running])
        )
    )
    if busy:
        raise HTTPException(409, f"Run {busy} is already in progress")
    q = select(TestCase.id).where(TestCase.project_id == project.id)
    q = q.where(TestCase.id.in_(body.test_case_ids)) if body.test_case_ids else q.where(TestCase.enabled.is_(True))
    ids = list(await db.scalars(q))
    if not ids:
        raise HTTPException(409, "No test cases to run. Explore the site and generate tests first.")
    run = TestRun(project=project, test_case_ids=body.test_case_ids and ids, total=len(ids), log=[])
    db.add(run)
    await db.commit()
    jobs.start(TestRun, run.id, run_tests)
    return run


@router.get("/projects/{project_id}/runs", response_model=Page[RunOut])
async def list_project_runs(project_id: str, db: DB, user: User, pager: Paging):
    project = await owned_project(db, project_id, user)
    return await paginate(db, select(TestRun).where(TestRun.project_id == project.id).order_by(TestRun.id.desc()), pager, RunOut)


@router.get("/runs", response_model=Page[RunOut])
async def list_runs(
    db: DB,
    user: User,
    pager: Paging,
    finished: bool = Query(default=False, description="Only completed or cancelled runs (the reports page)"),
):
    stmt = select(TestRun).where(TestRun.project_id.in_(my_project_ids(user)))
    if finished:
        stmt = stmt.where(TestRun.status.in_([JobStatus.completed, JobStatus.cancelled, JobStatus.timed_out]))
    return await paginate(db, stmt.order_by(TestRun.id.desc()), pager, RunOut)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: int, db: DB, user: User):
    return await owned(db, TestRun, run_id, user)


@router.get("/runs/{run_id}/executions", response_model=Page[ExecutionOut])
async def list_executions(
    run_id: int,
    db: DB,
    user: User,
    pager: Paging,
    status: ExecutionStatus | None = None,
):
    """A run's test results, a page at a time (a run can have hundreds), optionally one status."""
    await owned(db, TestRun, run_id, user)
    stmt = select(TestExecution).where(TestExecution.run_id == run_id)
    if status:
        stmt = stmt.where(TestExecution.status == status)
    return await paginate(db, stmt.order_by(TestExecution.id), pager, ExecutionOut)


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
async def cancel_run(run_id: int, db: DB, user: User):
    run = await owned(db, TestRun, run_id, user)
    if not jobs.cancel(TestRun, run_id):
        raise HTTPException(409, f"Run is {run.status}, not running")
    return run


@router.get("/runs/{run_id}/events")
async def run_events(run_id: int, db: DB, user: User):
    await owned(db, TestRun, run_id, user)
    return job_events(TestRun, run_id, RunOut)


@router.get("/runs/{run_id}/report.html", response_class=HTMLResponse)
async def report_html(run_id: int, db: DB, user: User, download: bool = False):
    await owned(db, TestRun, run_id, user)
    headers = {"Content-Disposition": f'attachment; filename="testpilot-run-{run_id}.html"'} if download else {}
    return HTMLResponse(await render_html(db, run_id), headers=headers)


@router.get("/runs/{run_id}/report.pdf")
async def report_pdf(run_id: int, db: DB, user: User):
    await owned(db, TestRun, run_id, user)
    try:
        path = await render_pdf(db, run_id)
    except BrowserError as exc:
        raise HTTPException(503, f"PDF rendering failed: {exc}") from exc
    return FileResponse(path, media_type="application/pdf", filename=f"testpilot-run-{run_id}.pdf")


async def _finished_report(db, run_id: int, user, fmt: str):
    run = await owned(db, TestRun, run_id, user)
    if run.status in (JobStatus.queued, JobStatus.running):
        raise HTTPException(409, f"Run {run_id} is still {run.status}; results can be exported once it has finished")
    report = await load_report(db, run_id)
    audit.event("report.exported", run=run_id, format=fmt, actor=getattr(user, "uid", user), via="token" if getattr(user, "is_token", False) else "session")
    return report


@router.get("/runs/{run_id}/report.junit.xml", responses={200: {"content": {"application/xml": {}}}})
async def report_junit(run_id: int, db: DB, user: User, download: bool = False):
    """JUnit XML for CI systems. Flaky tests carry `<flakyFailure>`, infrastructure problems are `<error>`, and an
    incomplete run adds an `IncompleteRun` error so it can never look green. See docs/CI_INTEGRATION.md."""
    body = to_junit(await _finished_report(db, run_id, user, "junit"))
    headers = {"Content-Disposition": f'attachment; filename="testpilot-run-{run_id}.junit.xml"'} if download else {}
    return Response(body, media_type="application/xml", headers=headers)


@router.get("/runs/{run_id}/report.json", responses={200: {"content": {"application/json": {}}}})
async def report_json(run_id: int, db: DB, user: User, download: bool = False):
    """The versioned JSON report (schema: docs/api/report.schema.json)."""
    body = to_json(await _finished_report(db, run_id, user, "json"))
    headers = {"Content-Disposition": f'attachment; filename="testpilot-run-{run_id}.json"'} if download else {}
    return Response(body, media_type="application/json", headers=headers)
