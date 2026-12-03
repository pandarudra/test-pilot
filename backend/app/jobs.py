"""Background jobs (explorations and test runs).

ponytail: jobs run as asyncio tasks inside the API process, with all state persisted
on the job row so the UI (SSE) and restarts see the truth. Limits: one process only,
and a restart marks in-flight jobs failed. Move to a real queue (Celery/RQ/arq + Redis)
when you need more than one API worker or jobs must survive restarts.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import update

from app.config import settings
from app.db import SessionLocal
from app.models import Exploration, JobStatus, TestRun

log = logging.getLogger(__name__)

JobModel = type[Exploration] | type[TestRun]
_tasks: dict[tuple[str, int], asyncio.Task] = {}
_slots = asyncio.Semaphore(settings.max_concurrent_jobs)
MAX_LOG_LINES = 300


class JobContext:
    """Handle a running job uses to report progress. Every call is persisted immediately."""

    def __init__(self, model: JobModel, job_id: int):
        self.model = model
        self.job_id = job_id

    async def update(self, **fields) -> None:
        async with SessionLocal() as db:
            await db.execute(update(self.model).where(self.model.id == self.job_id).values(**fields))
            await db.commit()

    async def log(self, message: str, **fields) -> None:
        stamp = datetime.now(UTC).strftime("%H:%M:%S")
        async with SessionLocal() as db:
            job = await db.get(self.model, self.job_id)
            if job is None:
                return
            job.log = [*job.log, f"[{stamp}] {message}"][-MAX_LOG_LINES:]
            job.current_action = message[:500]
            for k, v in fields.items():
                setattr(job, k, v)
            await db.commit()


def _key(model: JobModel, job_id: int) -> tuple[str, int]:
    return (model.__tablename__, job_id)


def start(model: JobModel, job_id: int, work: Callable[[JobContext], Awaitable[None]]) -> None:
    ctx = JobContext(model, job_id)

    async def runner() -> None:
        try:
            async with _slots:
                await ctx.update(status=JobStatus.running, started_at=datetime.now(UTC))
                await asyncio.wait_for(work(ctx), timeout=settings.job_timeout_seconds)
            await ctx.update(status=JobStatus.completed, progress=100, finished_at=datetime.now(UTC))
        except asyncio.CancelledError:
            await ctx.log("Cancelled by user", status=JobStatus.cancelled, finished_at=datetime.now(UTC))
        except TimeoutError:
            await ctx.log(
                f"Timed out after {settings.job_timeout_seconds:.0f}s",
                status=JobStatus.timed_out,
                error="Job timed out",
                finished_at=datetime.now(UTC),
            )
        except Exception as exc:  # job boundary: record any failure on the row instead of losing it
            log.exception("job %s %s failed", model.__tablename__, job_id)
            reason = str(exc) or type(exc).__name__
            await ctx.log(
                f"Failed: {reason}", status=JobStatus.failed, error=reason[:2000], finished_at=datetime.now(UTC)
            )
        finally:
            _tasks.pop(_key(model, job_id), None)

    _tasks[_key(model, job_id)] = asyncio.create_task(runner())


def cancel(model: JobModel, job_id: int) -> bool:
    task = _tasks.get(_key(model, job_id))
    if task is None:
        return False
    task.cancel()
    return True


async def mark_interrupted() -> None:
    """On startup, nothing can still be running: fail jobs a previous process left behind."""
    async with SessionLocal() as db:
        for model in (Exploration, TestRun):
            await db.execute(
                update(model)
                .where(model.status.in_([JobStatus.queued, JobStatus.running]))
                .values(status=JobStatus.failed, error="Interrupted by server restart", finished_at=datetime.now(UTC))
            )
        await db.commit()


async def shutdown() -> None:
    tasks = list(_tasks.values())
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
