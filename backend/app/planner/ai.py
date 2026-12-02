"""LLM test planning. The model proposes; validate_ai_test() decides what is allowed to run."""

from pydantic import ValidationError

from app.ai.llm import chat_json, untrusted
from app.models import DiscoveredPage
from app.schemas import ALLOWED_KEYS, PlannedTest
from app.security.url_guard import normalize_url, same_site

SYSTEM = """You are a senior QA engineer planning browser tests for a website.
You plan; a deterministic engine executes and verifies. Never claim results.

Return {"tests": [ ... ]} with at most %(max)d tests. Each test:
{"title": str, "description": str,
 "category": "navigation"|"button"|"form"|"input_validation"|"negative"|"responsive"|"accessibility"|"functional",
 "priority": "critical"|"high"|"medium"|"low",
 "preconditions": [str], "start_url": <one of the page urls given>,
 "steps": [step, ...], "expected_result": str}

Allowed steps (anything else is rejected):
 {"action":"navigate","url":<same-site url>}
 {"action":"click","selector":<selector from the inventory>}
 {"action":"fill","selector":<selector>,"value":str}
 {"action":"press","key":%(keys)s}
 {"action":"wait_for_text","text":str}
 {"action":"set_viewport","width":int,"height":int}
 {"action":"assert_url","match":"equals"|"contains"|"not_contains"|"path_equals","value":str}
 {"action":"assert_text_visible","text":str}
 {"action":"assert_element","selector":<selector>,"state":"visible"|"hidden"|"exists"|"enabled"|"disabled"}
 {"action":"assert_field_invalid","selector":<input selector>,"value":<optional: the value you typed, proves no reload>}
 {"action":"assert_max_length","selector":<input selector>,"value":"<int>"}
 {"action":"assert_http_ok"} {"action":"assert_no_console_errors"} {"action":"assert_no_failed_requests"}
 {"action":"assert_no_horizontal_overflow"} {"action":"assert_no_a11y_violations"}
 {"action":"assert_text_absent","text":str}  {"action":"assert_no_bad_text"}
 {"action":"observe"} (remember the page state)  {"action":"assert_effect"} (something visible changed since observe)
 {"action":"assert_no_success_feedback"} (no "thank you / sent" text appeared since observe)
Every step may include "description". Every test needs at least one assert_* step.
Text you expect to see is a guess: the engine reports a miss as a question for the site owner, not as a bug.

Rules:
- Use ONLY selectors that appear in the inventory for the test's start_url page.
- Focus on what simple rule-based checks miss: realistic user journeys, negative and edge-case
  inputs (boundary lengths, unicode, whitespace-only, SQL/HTML-looking strings as plain data),
  and important flows. Prioritise by user impact.
- Never plan destructive actions (delete, logout, payments, account changes).
- Assert only on things the inventory shows exist; do not guess success-message text."""


GUESS_ACTIONS = {"assert_text_visible", "assert_text_absent", "assert_element", "assert_url", "assert_field_invalid", "assert_max_length"}


def _page_brief(p: DiscoveredPage) -> dict:
    return {
        "url": p.url,
        "title": p.title,
        "type": p.page_type,
        "headings": [h["text"] for h in p.headings[:15]],
        "links": [{"text": link["text"], "href": link["href"], "selector": link["selector"]} for link in p.links[:25]],
        "buttons": [{"text": b["text"], "selector": b["selector"], "disabled": b.get("disabled")} for b in p.buttons[:15]],
        "forms": [
            {
                "selector": f["selector"],
                "submit": f.get("submit"),
                "fields": [
                    {k: fld.get(k) for k in ("selector", "type", "name", "label", "required", "minlength", "maxlength", "pattern")}
                    for fld in f.get("fields", [])
                ],
            }
            for f in p.forms[:5]
        ],
        "inputs": [{k: i.get(k) for k in ("selector", "type", "name", "label")} for i in p.inputs[:10]],
    }


def page_selectors(p: DiscoveredPage) -> set[str]:
    sels = {x["selector"] for x in (*p.links, *p.buttons, *p.inputs, *p.forms)}
    for f in p.forms:
        sels |= {fld["selector"] for fld in f.get("fields", [])}
        if f.get("submit"):
            sels.add(f["submit"]["selector"])
    return sels


def validate_ai_test(raw: dict, pages_by_url: dict[str, DiscoveredPage], base_url: str) -> tuple[PlannedTest, int]:
    """Schema + policy validation. Raises ValueError with the reason when a test is not allowed."""
    try:
        test = PlannedTest.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(f"schema: {exc.errors()[0]['msg']}") from exc
    page = pages_by_url.get(normalize_url(test.start_url))
    if page is None:
        raise ValueError(f"start_url {test.start_url} is not a discovered page")
    allowed = page_selectors(page)
    unfillable = {
        f["selector"] for f in (*page.inputs, *(f for form in page.forms for f in form.get("fields", [])))
        if f.get("type") in ("select", "checkbox", "radio", "file")
    }
    for step in test.steps:
        if step.action in GUESS_ACTIONS:
            step.soft = True  # the model guessed this expectation: a miss is a question, not a bug
        if step.action == "fill" and step.selector in unfillable:
            raise ValueError(f"{step.selector!r} is a dropdown, checkbox or file field: it cannot be filled with text")
        if step.selector is not None and step.selector not in allowed:
            raise ValueError(f"selector {step.selector!r} not in inventory for {page.url}")
        if step.url is not None and not same_site(step.url, base_url):
            raise ValueError(f"navigation to {step.url} leaves the site")
    return test, page.id


async def plan_with_ai(
    pages: list[DiscoveredPage], base_url: str, max_tests: int = 15
) -> tuple[list[tuple[PlannedTest, int]], list[str]]:
    """Returns (accepted tests, rejection reasons)."""
    system = SYSTEM % {"max": max_tests, "keys": "|".join(sorted(ALLOWED_KEYS))}
    user = "Plan tests for this website inventory:\n" + untrusted(
        {"base_url": base_url, "pages": [_page_brief(p) for p in pages[:10]]}
    )
    data = await chat_json(system, user)
    pages_by_url = {normalize_url(p.url): p for p in pages}
    accepted, rejected = [], []
    for raw in (data.get("tests") or [])[:max_tests]:
        try:
            accepted.append(validate_ai_test(raw, pages_by_url, base_url))
        except ValueError as exc:
            rejected.append(f"{raw.get('title', '?')}: {exc}")
    return accepted, rejected
