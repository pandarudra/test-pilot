"""AI-recorded multi-step journeys ("add an item, then open the cart").

The model drives a real browser one step at a time (observe, choose, act) and the run is saved as an ordinary
deterministic test. The model never decides pass or fail:
- every action is validated against the page it is on (allowlisted, selector must exist, same site, nothing destructive);
- the only thing it may add is an *anomaly*: text that is literally on the page and looks wrong for the journey
  (a total of $0 with items in the cart). That becomes a soft `assert_text_absent`, so the owner is asked about it
  rather than a bug being filed on the model's say-so;
- replays are plain steps, so they cost no LLM calls and give the same answer every time.
"""

import json
import logging
import time

from pydantic import ValidationError

from app.ai.llm import LLMError, chat_json, untrusted
from app.browser.base import BrowserError, BrowserSession
from app.config import settings
from app.explorer.crawler import DESTRUCTIVE_WORDS, EXTRACT_JS
from app.jobs import JobContext
from app.models import Priority, TestCategory
from app.schemas import ALLOWED_KEYS, PlannedTest, TestStep
from app.security.url_guard import normalize_url, same_site

log = logging.getLogger(__name__)

MAX_STEPS = 6
DRIVE_ACTIONS = {"navigate", "click", "fill", "press", "wait_for_text"}
# Never act on controls like these while exploring on our own.
RISKY_WORDS = (*DESTRUCTIVE_WORDS, "pay", "purchase", "place order", "buy now", "confirm order", "cancel")

GOALS_SYSTEM = """You are a QA lead. From this website inventory choose up to %(n)d user journeys worth testing that need
MORE THAN ONE action across the site (for example: add an item, then open the cart and check it; open a menu, then a page;
fill a field, apply a filter, check the list). Put the journeys that change state and then verify the result FIRST. Skip anything needing a real account, payment, e-mail or destructive action.
Return {"journeys": [{"title": str, "goal": str (one sentence), "start_url": <one of the page urls>}]}."""

STEP_SYSTEM = """You drive a browser through ONE user journey, one step at a time, and a test is recorded from what you do.
You see the current page. Decide the next step toward the goal, or finish.

Return {"anomalies": [{"text": <exact text copied from the page>, "why": str}],
        "done": true|false,
        "step": null | {"action":"click","selector":<from the page>} | {"action":"fill","selector":<field selector>,"value":str}
                     | {"action":"navigate","url":<same-site url>} | {"action":"press","key":%(keys)s}
                     | {"action":"wait_for_text","text":str},
        "why": str}

Rules:
- Use ONLY selectors listed for this page. Never submit forms that send data (contact, sign-up, payment) or press anything destructive.
- "anomalies": things visible on THIS page that look wrong given the journey: a total of $0 while items are listed, a count that did not
  change, an empty list right after adding to it. Copy the text exactly as shown. Use [] when nothing is wrong.
  Normal content is NOT an anomaly: confirmations such as "Added to cart", headings, labels and prices are fine. Only flag text
  that contradicts other things visible on the same page or the steps you took. Do not flag things merely missing from the page.
- Set done=true (step null) when the goal is reached or cannot progress."""


def _selectors(inv: dict) -> dict[str, str]:
    """selector -> visible text, for everything the model may act on."""
    out = {x["selector"]: x.get("text", "") for x in (*inv["links"], *inv["buttons"])}
    for f in inv["inputs"]:
        out[f["selector"]] = f.get("label", "")
    for form in inv["forms"]:
        for f in form.get("fields", []):
            out[f["selector"]] = f.get("label", "")
        if form.get("submit"):
            out[form["submit"]["selector"]] = "FORM SUBMIT: " + form["submit"].get("text", "")
    return out


def brief_of(inv: dict, with_text: bool = False) -> dict:
    brief = {
        "url": inv["url"],
        "title": inv.get("title", ""),
        "headings": [h["text"] for h in inv["headings"][:10]],
        "links": [{"text": x["text"], "href": x["href"], "selector": x["selector"]} for x in inv["links"][:25] if x.get("visible")],
        "buttons": [{"text": b["text"], "selector": b["selector"]} for b in inv["buttons"][:15] if b.get("visible")],
        "fields": [
            {"selector": f["selector"], "type": f["type"], "label": f.get("label"), "name": f.get("name")}
            for f in (*inv["inputs"], *(f for form in inv["forms"] for f in form.get("fields", [])))[:15]
        ],
        "forms": [{"submit_selector": (form.get("submit") or {}).get("selector")} for form in inv["forms"][:5]],
    }
    if with_text:
        brief["visible_text"] = inv.get("text_sample", "")
    return brief


def check_step(raw: dict, inv: dict, base_url: str) -> TestStep:
    """Validate one model-chosen step against the page it will run on. Raises ValueError with the reason."""
    if not isinstance(raw, dict) or raw.get("action") not in DRIVE_ACTIONS:
        raise ValueError(f"action {raw.get('action') if isinstance(raw, dict) else raw!r} is not allowed here")
    try:
        step = TestStep.model_validate({k: v for k, v in raw.items() if k in {"action", "selector", "value", "url", "key", "text", "description"}})
    except ValidationError as exc:
        raise ValueError(exc.errors()[0]["msg"]) from exc
    known = _selectors(inv)
    if step.selector is not None:
        label = known.get(step.selector)
        if label is None:
            raise ValueError(f"selector {step.selector!r} is not on this page")
        if label.startswith("FORM SUBMIT") and not settings.explore_submit_forms:
            raise ValueError("submitting forms is disabled (EXPLORE_SUBMIT_FORMS)")
        if any(w in label.lower() for w in RISKY_WORDS):
            raise ValueError(f"'{label}' looks destructive or financial")
        step.description = step.description or (f"Click '{label}'" if step.action == "click" else f"Fill '{label}'")
    if step.url is not None and not same_site(step.url, base_url):
        raise ValueError("navigation leaves the site")
    if step.action == "fill":
        fields = (*inv["inputs"], *(f for form in inv["forms"] for f in form.get("fields", [])))
        if any(f["selector"] == step.selector and f.get("type") in ("select", "checkbox", "radio", "file") for f in fields):
            raise ValueError("this field type cannot be filled with text (dropdowns and checkboxes are not supported yet)")
    if step.action == "fill" and len(step.value or "") > 200:
        raise ValueError("value too long")
    return step


async def _view(browser: BrowserSession) -> dict:
    return json.loads(await browser.evaluate(EXTRACT_JS))


async def record_journey(
    browser: BrowserSession, title: str, goal: str, start_url: str, base_url: str, ctx: JobContext, deadline: float
) -> PlannedTest | None:
    from app.executor.runner import (  # local: runner imports the AI and bug modules
        fresh_state,
        run_action,
    )

    await browser.navigate(start_url)
    await fresh_state(browser, start_url)
    steps: list[TestStep] = []
    history: list[str] = []
    anomalies = 0
    for _ in range(MAX_STEPS + 1):
        if time.monotonic() > deadline:
            await ctx.log(f"Journey '{title}': time budget used up, saving what was recorded")
            break
        inv = await _view(browser)
        user = "Goal: " + goal + "\nSteps so far: " + (" -> ".join(history) or "none") + "\nCurrent page:\n" + untrusted(brief_of(inv, with_text=True))
        data = await chat_json(STEP_SYSTEM % {"keys": "|".join(sorted(ALLOWED_KEYS))}, user)
        page_text = inv.get("text_sample", "")
        for a in (data.get("anomalies") or [])[:3]:
            text = (a.get("text") or "").strip() if isinstance(a, dict) else ""
            if text and 3 <= len(text) <= 200 and text in page_text:  # grounded: the text really is on the page
                steps.append(TestStep(action="assert_text_absent", text=text, soft=True,
                                      description=f"AI flagged: {str(a.get('why', ''))[:200] or 'looks wrong'}"))
                anomalies += 1
        if data.get("done") or not data.get("step") or len([s for s in steps if not s.is_assertion]) >= MAX_STEPS:
            break
        try:
            step = check_step(data["step"], inv, base_url)
        except ValueError as exc:
            await ctx.log(f"Journey '{title}': step rejected ({exc})")
            break
        try:
            await run_action(step, browser, base_url)
        except BrowserError as exc:
            await ctx.log(f"Journey '{title}': step failed while recording ({exc})")
            break
        if not same_site(await browser.get_current_url(), base_url):
            await ctx.log(f"Journey '{title}': left the site, stopping")
            await browser.navigate(start_url)
            break
        steps.append(step)
        history.append(step.description or step.action)
    if not any(not s.is_assertion for s in steps):
        return None
    steps += [
        TestStep(action="assert_no_console_errors", description="No JavaScript errors along the journey"),
        TestStep(action="assert_no_failed_requests", description="No failed requests along the journey"),
        TestStep(action="assert_no_bad_text", description="No broken text at the end of the journey"),
    ]
    await ctx.log(f"Recorded journey '{title}': {len(steps) - 3} step(s), {anomalies} anomaly(ies)")
    return PlannedTest(
        title=f"Journey: {title}"[:300],
        description=f"{goal} (recorded by AI, replayed deterministically)",
        category=TestCategory.functional,
        priority=Priority.high,
        start_url=start_url,
        steps=steps[:25],
        expected_result=goal,
    )


async def record_journeys(ctx: JobContext, browser: BrowserSession, inventories: list[dict], base_url: str) -> list[dict]:
    """Returns PlannedTest dicts. Any LLM trouble ends recording early; nothing here may fail the exploration."""
    n = settings.journeys_per_exploration
    if n <= 0 or not settings.llm_enabled or len(inventories) < 1:
        return []
    out: list[dict] = []
    deadline = time.monotonic() + settings.journey_budget_seconds
    try:
        data = await chat_json(GOALS_SYSTEM % {"n": n}, "Inventory:\n" + untrusted({"base_url": base_url, "pages": [brief_of(i) for i in inventories[:10]]}))
        known = {normalize_url(i["url"]) for i in inventories}
        for j in (data.get("journeys") or [])[:n]:
            if time.monotonic() > deadline:
                break
            start = j.get("start_url") or ""
            if normalize_url(start) not in known or not j.get("goal"):
                continue
            try:
                planned = await record_journey(browser, str(j.get("title") or j["goal"])[:120], str(j["goal"])[:300], start, base_url, ctx, deadline)
            except BrowserError as exc:
                await ctx.log(f"Journey '{j.get('title')}' could not be recorded: {exc}")
                continue
            if planned:
                out.append(planned.model_dump(mode="json", exclude_none=True))
    except LLMError as exc:
        await ctx.log(f"Journey recording stopped: {exc}")
    except (KeyError, TypeError, ValueError) as exc:
        log.warning("journey recording failed: %s", exc)
        await ctx.log(f"Journey recording stopped: unexpected model output ({exc})")
    return out
