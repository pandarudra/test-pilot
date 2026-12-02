"""Deterministic assertions. Each returns (passed, detail); detail is the evidence shown to users."""

import json
from urllib.parse import urlsplit

from app.browser.base import BrowserSession
from app.schemas import TestStep
from app.security.url_guard import normalize_url, same_site

IGNORED_FAILED_PATHS = ("/favicon.ico",)


def _js(value: str) -> str:
    return json.dumps(value)  # safe string literal for injected scripts


def _path(url: str) -> str:
    return urlsplit(normalize_url(url)).path or "/"


def url_matches(current: str, match: str, value: str) -> bool:
    if match == "equals":
        return normalize_url(current) == normalize_url(value)
    if match == "contains":
        return value in current
    if match == "not_contains":
        return value not in current
    if match == "path_equals":
        return _path(current) == _path("http://x" + value if value.startswith("/") else value)
    raise ValueError(f"unknown url match '{match}'")


def failed_same_site(events: list[dict], base_url: str) -> list[dict]:
    return [
        e
        for e in events
        if same_site(e.get("url", ""), base_url)
        and ((e.get("status") or 0) >= 400 or e.get("failure"))
        and not urlsplit(e["url"]).path.endswith(IGNORED_FAILED_PATHS)
    ]


async def check(step: TestStep, browser: BrowserSession, base_url: str) -> tuple[bool, str]:
    a = step.action
    if a == "assert_url":
        current = await browser.get_current_url()
        ok = url_matches(current, step.match, step.value)  # type: ignore[arg-type]
        return ok, f"URL is {current} (expected {step.match} {step.value})"

    if a == "assert_text_visible":
        found = await browser.evaluate(f"(document.body?.innerText || '').includes({_js(step.text)})")
        return bool(found), f"Text {step.text!r} {'is' if found else 'is not'} visible on the page"

    if a == "assert_element":
        ok = await browser.is_state(step.selector, step.state)  # type: ignore[arg-type]
        return ok, f"Element {step.selector} {'is' if ok else 'is not'} {step.state}"

    if a == "assert_http_ok":
        status = await browser.evaluate(
            "(performance.getEntriesByType('navigation')[0] || {}).responseStatus || 0"
        )
        status = int(status or 0)
        if status == 0:
            return True, "HTTP status not exposed by the browser for this document (treated as unknown, not failed)"
        return status < 400, f"Document HTTP status {status} at {await browser.get_current_url()}"

    if a == "assert_no_console_errors":
        errors = await browser.get_console_errors()
        return not errors, f"{len(errors)} console error(s)" + (f": {errors[0][:300]}" if errors else "")

    if a == "assert_no_failed_requests":
        failed = failed_same_site(await browser.get_network_events(), base_url)
        detail = "; ".join(f"{e['method']} {e['url']} -> {e.get('status') or e.get('failure')}" for e in failed[:5])
        return not failed, f"{len(failed)} failed request(s)" + (f": {detail}" if failed else "")

    if a == "assert_no_horizontal_overflow":
        raw = await browser.evaluate(
            """JSON.stringify((() => {
              const vw = window.innerWidth, sw = document.documentElement.scrollWidth;
              let worst = null;
              if (sw > vw + 1) for (const el of document.body.querySelectorAll('*')) {
                const r = el.getBoundingClientRect();
                if (r.right > vw + 1 && (!worst || r.right > worst.right))
                  worst = {right: Math.round(r.right), tag: el.tagName.toLowerCase(), id: el.id, cls: String(el.className).slice(0, 60)};
              }
              return {vw, sw, worst};
            })())"""
        )
        info = json.loads(raw)
        ok = info["sw"] <= info["vw"] + 1
        culprit = f"; widest element: {info['worst']}" if info.get("worst") else ""
        return ok, f"Page width {info['sw']}px in a {info['vw']}px viewport{culprit}"

    if a == "assert_field_invalid":
        raw = await browser.evaluate(
            f"""JSON.stringify((() => {{
              const el = document.querySelector({_js(step.selector)});
              if (!el) return {{found: false}};
              const invalid = (el.validity && !el.validity.valid) || el.getAttribute('aria-invalid') === 'true';
              return {{found: true, invalid, value: el.value, message: el.validationMessage || ''}};
            }})())"""
        )
        info = json.loads(raw)
        if not info["found"]:
            return False, f"Field {step.selector} not found after submit"
        if step.value is not None and info["value"] != step.value:
            # The page reloaded: the form was accepted and the field we checked is a fresh one.
            return False, f"Form was submitted with {step.value!r}; the input was not rejected"
        msg = f" ({info['message']})" if info.get("message") else ""
        return info["invalid"], f"Field {step.selector} is {'invalid' if info['invalid'] else 'accepted as valid'}{msg}"

    if a == "assert_max_length":
        length = await browser.evaluate(f"(document.querySelector({_js(step.selector)})?.value || '').length")
        limit = int(step.value)  # type: ignore[arg-type]
        return int(length) <= limit, f"Field holds {length} characters (limit {limit})"

    if a == "assert_no_a11y_violations":
        violations = [v for v in await browser.a11y_audit() if v.get("impact") in ("serious", "critical")]
        detail = "; ".join(f"{v['id']} ({v['impact']}, {v['nodes']} node(s))" for v in violations[:5])
        return not violations, f"{len(violations)} serious/critical violation(s)" + (f": {detail}" if violations else "")

    raise ValueError(f"'{a}' is not an assertion")
