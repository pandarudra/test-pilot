"""The one place test results are counted and grouped by section, so the analytics page and the Excel workbook
can never disagree."""

from collections import Counter
from urllib.parse import unquote, urlsplit

OUTCOMES = ("passed", "failed", "error", "flaky", "needs_review", "skipped", "not_run")


def section_of(url: str) -> str:
    """The part of the site a page belongs to: its first path segment ("/settings/profile" -> "Settings")."""
    first = next((s for s in urlsplit(url or "").path.split("/") if s), "")
    name = unquote(first).rsplit(".", 1)[0].replace("-", " ").replace("_", " ").strip()
    if not name or name.lower() == "index":
        return "Home"
    return (name[0].upper() + name[1:])[:60]


def _tally(statuses: list[str]) -> dict:
    count = Counter(statuses)
    judged = count["passed"] + count["failed"]  # flaky, errors and open questions are neither a pass nor a fail
    return {
        "cases": len(statuses),
        **{o: count[o] for o in OUTCOMES},
        "pass_rate": count["passed"] / judged if judged else None,
    }


def summarize(cases: list, status_of: dict[int, str | None], bugs: list) -> dict:
    """`status_of` maps a test case id to its latest outcome; `bugs` are the project's bugs."""
    sections: dict[str, list[str]] = {}
    categories: dict[str, list[str]] = {}
    for case in cases:
        status = str(status_of.get(case.id) or "not_run")
        sections.setdefault(section_of(case.start_url), []).append(status)
        categories.setdefault(str(case.category), []).append(status)
    open_bugs = [b for b in bugs if b.status == "open"]
    bug_sections = Counter(section_of(b.affected_url) for b in open_bugs)
    for name in bug_sections:
        sections.setdefault(name, [])
    return {
        "totals": _tally([s for group in categories.values() for s in group]),
        "sections": sorted(
            ({"name": n, **_tally(s), "open_bugs": bug_sections[n]} for n, s in sections.items()),
            key=lambda r: (-(r["failed"] + r["open_bugs"]), -r["cases"], r["name"]),
        ),
        "categories": sorted(({"name": n, **_tally(s)} for n, s in categories.items()), key=lambda r: -r["cases"]),
        "severities": {s: sum(1 for b in open_bugs if b.severity == s) for s in ("critical", "high", "medium", "low")},
        "open_bugs": len(open_bugs),
    }
