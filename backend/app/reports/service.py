import base64
from collections import Counter
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.browser import open_session
from app.config import settings
from app.models import Bug, BugStatus, Project, TestCase, TestRun
from app.reports import playwright
from app.storage import new_path

_env = Environment(loader=FileSystemLoader(Path(__file__).parent), autoescape=select_autoescape(["j2", "html"]))
MAX_IMAGES = 25


def _data_uri(rel: str) -> str | None:
    path = settings.storage_dir / rel
    if not path.is_file():
        return None
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


async def render_html(db: AsyncSession, run_id: int) -> str:
    run = await db.scalar(select(TestRun).where(TestRun.id == run_id).options(selectinload(TestRun.executions)))
    if run is None:
        raise LookupError("run not found")
    project = await db.get(Project, run.project_id)
    bug_ids = {e.bug_id for e in run.executions if e.bug_id}
    bugs = list(await db.scalars(select(Bug).where(Bug.id.in_(bug_ids)))) if bug_ids else []
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    bugs.sort(key=lambda b: order[b.severity])
    questions = [b for b in bugs if b.status == BugStatus.needs_review]
    bugs = [b for b in bugs if b.status not in (BugStatus.needs_review, BugStatus.ignored)]
    images = {b.screenshot_path: _data_uri(b.screenshot_path) for b in (bugs + questions)[:MAX_IMAGES] if b.screenshot_path}
    done = run.passed + run.failed
    ids = [e.test_case_id for e in run.executions if e.test_case_id]
    cases = list(await db.scalars(select(TestCase).where(TestCase.id.in_(ids)).order_by(TestCase.id))) if ids else []
    return _env.get_template("report.html.j2").render(
        project=project,
        run=run,
        executions=run.executions,
        playwright=playwright.spec(cases, project.base_url, f"{project.name}: run {run.id}") if cases else "",
        bugs=bugs,
        questions=questions,
        images=images,
        success_rate=f"{run.passed / done:.0%}" if done else "n/a",
        by_severity=dict(Counter(b.severity.value for b in bugs)),
        by_category=dict(Counter(b.category.value for b in bugs)),
    )


async def render_pdf(db: AsyncSession, run_id: int) -> Path:
    """Print the HTML report to PDF with the same browser layer (no extra PDF dependency)."""
    html = await render_html(db, run_id)
    html_path, _ = new_path("reports", f"run-{run_id}.html")
    pdf_path, _ = new_path("reports", f"run-{run_id}.pdf")
    html_path.write_text(html)
    async with open_session("report") as browser:
        await browser.open_document(html_path.resolve())
        await browser.pdf(str(pdf_path))
    return pdf_path
