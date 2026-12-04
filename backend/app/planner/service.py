from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLMError
from app.explorer.crawler import latest_pages
from app.models import Exploration, Project, TestCase, TestCategory
from app.planner import ai, rules
from app.schemas import GenerateResult, PlannedTest
from app.security.url_guard import normalize_url

CAPABILITIES = {
    TestCategory.responsive: ["navigate", "viewport"],
    TestCategory.accessibility: ["navigate", "a11y_audit"],
}


def _row(project_id: int, key: str, test: PlannedTest, page_id: int, source: str) -> TestCase:
    caps = CAPABILITIES.get(test.category, ["navigate", "interact", "evaluate"])
    # Tests that submit real data stay off until a human enables them.
    enabled = not any("Submits real data" in p or p == rules.ACTS_ON_ACCOUNT for p in test.preconditions)
    return TestCase(
        project_id=project_id,
        page_id=page_id,
        key=key,
        title=test.title[:300],
        description=test.description,
        category=test.category,
        priority=test.priority,
        preconditions=test.preconditions,
        start_url=test.start_url,
        steps=[s.model_dump(exclude_none=True) for s in test.steps],
        expected_result=test.expected_result,
        required_capabilities=caps,
        source=source,
        enabled=enabled,
    )


async def generate_tests(db: AsyncSession, project: Project, use_ai: bool, replace: bool) -> GenerateResult:
    pages = await latest_pages(db, project.id)
    if not pages:
        raise ValueError("Explore the website first: no discovered pages yet.")

    if replace:
        await db.execute(delete(TestCase).where(TestCase.project_id == project.id))
        await db.flush()

    planned = [(t, pid, "rule") for t, pid in rules.generate(pages, project.base_url)]
    # Journeys the explorer recorded: plain deterministic tests now, so they cost nothing to replay.
    exploration = await db.get(Exploration, pages[0].exploration_id)
    by_url = {normalize_url(p.url): p.id for p in pages}
    for raw in (exploration.journeys if exploration else []) or []:
        try:
            planned.append((PlannedTest.model_validate(raw), by_url.get(normalize_url(raw["start_url"]), pages[0].id), "journey"))
        except (ValueError, KeyError):
            continue  # a journey recorded under an older schema is skipped, not fatal
    ai_error, ai_rejected, ai_count = None, 0, 0
    public = [p for p in pages if not (p.counts or {}).get("authenticated")]  # signed-in pages never reach the AI
    if use_ai and not public:
        ai_error = "Every discovered page is behind your login, and those are not sent to the AI model."
    elif use_ai:
        try:
            accepted, rejected = await ai.plan_with_ai(public, project.base_url)
            planned += [(t, pid, "ai") for t, pid in accepted]
            ai_count, ai_rejected = len(accepted), len(rejected)
            if rejected and not accepted:
                ai_error = "All AI tests were rejected by validation: " + "; ".join(rejected[:3])
        except LLMError as exc:
            ai_error = str(exc)

    # Number new tests after the ones already kept, skipping any key still in use.
    start = await db.scalar(select(func.count()).select_from(TestCase).where(TestCase.project_id == project.id))
    existing_keys = set(await db.scalars(select(TestCase.key).where(TestCase.project_id == project.id)))
    n = start or 0
    for test, page_id, source in planned:
        n += 1
        while f"TC-{n:03d}" in existing_keys:
            n += 1
        db.add(_row(project.id, f"TC-{n:03d}", test, page_id, source))
    await db.commit()
    return GenerateResult(
        created=len(planned),
        rule_based=sum(1 for _, _, src in planned if src == "rule"),
        ai_generated=ai_count,
        journeys=sum(1 for _, _, src in planned if src == "journey"),
        ai_rejected=ai_rejected,
        ai_error=ai_error,
    )
