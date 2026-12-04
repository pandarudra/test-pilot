from dataclasses import asdict

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.ai.llm import available_models
from app.api.deps import DB, User, claim_orphans, my_project_ids, owned_by
from app.auth import current_user
from app.browser.base import ENGINES
from app.config import settings
from app.models import (
    Bug,
    BugStatus,
    ExecutionStatus,
    Exploration,
    Project,
    TestCase,
    TestExecution,
    TestRun,
)
from app.schemas import DashboardStats, IsolationOut, SettingsOut
from app.security import sandbox

public = APIRouter(tags=["Meta"])
router = APIRouter(tags=["Meta"], dependencies=[Depends(current_user)])


@public.get("/health")
async def health():
    return {"status": "running..."}


@router.get("/api/dashboard", response_model=DashboardStats)
async def dashboard(db: DB, user: User):
    await claim_orphans(db, user)
    mine = my_project_ids(user)

    async def count(model, *where) -> int:
        return await db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    my_runs = select(TestRun.id).where(TestRun.project_id.in_(mine))
    by_status = dict(
        (
            await db.execute(
                select(TestExecution.status, func.count()).where(TestExecution.run_id.in_(my_runs)).group_by(TestExecution.status)
            )
        ).all()
    )
    passed = by_status.get(ExecutionStatus.passed, 0)
    failed = by_status.get(ExecutionStatus.failed, 0)
    by_severity = dict(
        (
            await db.execute(
                select(Bug.severity, func.count())
                .where(Bug.status == BugStatus.open, Bug.project_id.in_(mine))
                .group_by(Bug.severity)
            )
        ).all()
    )

    activity = []
    mine_rows = (await db.execute(select(Project.id, Project.public_id, Project.name).where(owned_by(user)))).all()
    names = {pid: name for pid, _, name in mine_rows}
    uids = {pid: uid for pid, uid, _ in mine_rows}
    for e in await db.scalars(select(Exploration).where(Exploration.project_id.in_(mine)).order_by(Exploration.id.desc()).limit(8)):
        activity.append({"kind": "exploration", "id": e.id, "project_id": uids.get(e.project_id), "project": names.get(e.project_id),
                         "status": e.status, "summary": f"{e.pages_found} page(s) discovered", "at": e.created_at})
    for r in await db.scalars(select(TestRun).where(TestRun.project_id.in_(mine)).order_by(TestRun.id.desc()).limit(8)):
        activity.append({"kind": "run", "id": r.id, "project_id": uids.get(r.project_id), "project": names.get(r.project_id),
                         "status": r.status, "summary": f"{r.passed}/{r.total} passed, {r.failed} failed", "at": r.created_at})
    activity.sort(key=lambda a: a["at"], reverse=True)

    return DashboardStats(
        projects=await count(Project, owned_by(user)),
        explorations=await count(Exploration, Exploration.project_id.in_(mine)),
        test_runs=await count(TestRun, TestRun.project_id.in_(mine)),
        test_cases=await count(TestCase, TestCase.project_id.in_(mine)),
        passed=passed,
        failed=failed,
        errored=by_status.get(ExecutionStatus.error, 0),
        needs_review=await count(Bug, Bug.status == BugStatus.needs_review, Bug.project_id.in_(mine)),
        open_bugs=await count(Bug, Bug.status == BugStatus.open, Bug.project_id.in_(mine)),
        success_rate=round(passed / (passed + failed), 4) if passed + failed else None,
        bugs_by_severity={str(k): v for k, v in by_severity.items()},
        recent_activity=activity[:10],
    )


@router.get("/api/settings", response_model=SettingsOut)
async def get_settings():
    models = await available_models()
    db_kind = settings.database_url.split(":", 1)[0].split("+")[0]
    iso = await sandbox.status()
    return SettingsOut(
        browser_isolation=IsolationOut(mode=sandbox.mode(), available=iso.available, resource_limits=iso.cgroup_limits, reason=iso.reason),
        llm_enabled=settings.llm_enabled,
        llm_model=settings.llm_model,
        llm_base_url=settings.llm_base_url,
        llm_model_available=None if models is None else settings.llm_model in models,
        llm_models=[m for m in (models or []) if not any(x in m for x in ("embed", "guard", "safety", "retriever", "topic-control", "gliner", "pii", "detector", "calibration", "starcoder", "cosmos", "reward", "rerank"))][:40],
        browser_engine=settings.browser_engine,
        engines={name: {**asdict(e), "capabilities": sorted(e.capabilities)} for name, e in ENGINES.items()},
        allow_private_targets=settings.allow_private_targets,
        max_pages=settings.max_pages,
        max_depth=settings.max_depth,
        max_concurrent_jobs=settings.max_concurrent_jobs,
        database=db_kind,
    )
