"""Test cases as Playwright (TypeScript) code a developer can paste into a project and run.

Selectors, values and titles come from the website, so every one of them goes into the file as a JSON string literal.
The checks mirror app/executor/assertions.py; what cannot be reproduced without an extra package is marked fixme.
No password or saved-login value is ever written: signed-in tests read a storage state file you create yourself.
"""

import json
from urllib.parse import urlsplit

from app.executor.assertions import BAD_TEXT_JS, STATE_JS, SUCCESS_RE
from app.login_session import AUTH_PRECONDITION
from app.metrics import section_of


def _s(value: object) -> str:
    return json.dumps(value if value is not None else "", ensure_ascii=True)  # ASCII also escapes U+2028/9


def _line(text: str) -> str:
    return " ".join(str(text).split())  # a comment must never break out of its line


def _locator(selector: str | None) -> str:
    return f"page.locator({_s(selector)}).first()"


def _step(step: dict) -> list[str]:
    a, sel, value, text = step.get("action"), step.get("selector"), step.get("value"), step.get("text")
    soft = "expect.soft" if step.get("soft") else "expect"
    if a == "navigate":
        return [f"await page.goto(at({_s(step.get('url'))}));"]
    if a == "click":
        return [f"await {_locator(sel)}.click();", "await settle(page);"]
    if a == "fill":
        return [f"await {_locator(sel)}.fill({_s(value)});"]
    if a == "press":
        return [f"await page.keyboard.press({_s(step.get('key'))});", "await settle(page);"]
    if a == "wait_for_text":
        return [f"await expect(page.getByText({_s(text)}).first()).toBeVisible();"]
    if a == "set_viewport":
        return [f"await page.setViewportSize({{ width: {int(step['width'])}, height: {int(step['height'])} }});"]
    if a == "observe":
        return ["before = await observe(page, log);"]
    if a == "assert_url":
        match = step.get("match")
        if match == "contains":
            return [f"await {soft}.poll(() => page.url()).toContain({_s(value)});"]
        if match == "not_contains":
            return [f"{soft}(page.url()).not.toContain({_s(value)});"]
        if match == "path_equals":
            return [f"await {soft}.poll(() => path(page.url())).toBe(path(new URL({_s(value)}, BASE_URL).href));"]
        return [f"await {soft}.poll(() => bare(page.url())).toBe(bare(at({_s(value)})));"]
    if a == "assert_text_visible":
        return [f"await {soft}.poll(() => bodyText(page)).toContain({_s(text)});"]
    if a == "assert_text_absent":
        return [f"{soft}(await bodyText(page)).not.toContain({_s(text)});"]
    if a == "assert_element":
        state = step.get("state")
        if state == "exists":
            return [f"await {soft}.poll(() => page.locator({_s(sel)}).count()).toBeGreaterThan(0);"]
        matcher = {"visible": "toBeVisible", "hidden": "toBeHidden", "enabled": "toBeEnabled", "disabled": "toBeDisabled"}[state]
        return [f"await {soft}({_locator(sel)}).{matcher}();"]
    if a == "assert_http_ok":
        return [f"{soft}(log.status, 'document HTTP status').toBeLessThan(400);"]
    if a == "assert_no_console_errors":
        return [f"{soft}(log.consoleErrors, 'console errors').toEqual([]);"]
    if a == "assert_no_failed_requests":
        return [f"{soft}(log.failedRequests, 'failed same-site requests').toEqual([]);"]
    if a == "assert_no_horizontal_overflow":
        return [f"{soft}(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), 'horizontal overflow in px').toBeLessThanOrEqual(1);"]
    if a == "assert_field_invalid":
        kept = [f"await {soft}({_locator(sel)}).toHaveValue({_s(value)});"] if value is not None else []
        return [*kept, f"{soft}(await {_locator(sel)}.evaluate((el: any) => !el.validity?.valid || el.getAttribute('aria-invalid') === 'true'), 'field is flagged invalid').toBe(true);"]
    if a == "assert_max_length":
        return [f"{soft}((await {_locator(sel)}.inputValue()).length).toBeLessThanOrEqual({int(value)});"]
    if a == "assert_no_bad_text":
        return [f"{soft}(JSON.parse((await page.evaluate(BAD_TEXT)) as string), 'broken text on the page').toEqual([]);"]
    if a == "assert_effect":
        return ["await page.waitForTimeout(500);", "expect.soft(await observe(page, log), 'something observable changed').not.toEqual(before);"]
    if a == "assert_no_success_feedback":
        return ["await page.waitForTimeout(500);", f"{soft}(newSuccessMessages(before, await observe(page, log)), 'no success message').toEqual([]);"]
    return [f"test.fixme(true, {_s(f'{a} is not exported: run it in TestPilot')});"]


def _test(case, indent: str) -> list[str]:
    body = []
    if any(s.get("action") == "assert_no_a11y_violations" for s in case.steps):
        body.append("test.fixme(true, 'The accessibility audit needs @axe-core/playwright; run this one in TestPilot');")
    steps = [s for s in case.steps if s.get("action") != "assert_no_a11y_violations"]
    body += ["const log = watch(page);", "let before: Observation | undefined;", f"await page.goto(at({_s(case.start_url)}));", "await settle(page);"]
    for s in steps:
        if s.get("description"):
            body.append(f"// {_line(s['description'])}")
        body += _step(s)
    notes = [f"// Expected: {_line(case.expected_result)}"] if case.expected_result else []
    notes += [f"// Precondition: {_line(p)}" for p in case.preconditions or []]
    return [
        *(indent + n for n in notes),
        f"{indent}test({_s(f'{case.key} {case.title}')}, async ({{ page }}) => {{",
        *(f"{indent}  {line}" for line in body),
        f"{indent}}});",
        "",
    ]


_HELPERS = r"""
type Log = { status: number; requests: number; consoleErrors: string[]; failedRequests: string[] };
type Observation = { text: string; state: string };

/** Rewrites addresses recorded on the original site onto BASE_URL, so the same tests run against staging. */
const at = (url: string) => (url.startsWith(RECORDED) ? BASE_URL.replace(/\/$/, '') + url.slice(RECORDED.length) : url);
const bare = (url: string) => url.split(/[?#]/)[0].replace(/\/$/, '');
const path = (url: string) => new URL(url).pathname.replace(/(.)\/$/, '$1');
const bodyText = (page: Page) => page.evaluate(() => document.body?.innerText ?? '');

function watch(page: Page): Log {
  const log: Log = { status: 0, requests: 0, consoleErrors: [], failedRequests: [] };
  const sameSite = (url: string) => new URL(url).hostname === new URL(BASE_URL).hostname && !url.endsWith('/favicon.ico');
  page.on('pageerror', (e) => log.consoleErrors.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error' && !m.location().url.endsWith('/favicon.ico')) log.consoleErrors.push(m.text()); });
  page.on('request', () => { log.requests++; });
  page.on('response', (r) => {
    if (r.request().resourceType() === 'document' && r.frame() === page.mainFrame()) log.status = r.status();
    if (r.status() >= 400 && sameSite(r.url())) log.failedRequests.push(`${r.request().method()} ${r.url()} -> ${r.status()}`);
  });
  page.on('requestfailed', (r) => {
    const why = r.failure()?.errorText ?? 'failed';
    if (sameSite(r.url()) && !why.includes('ERR_ABORTED')) log.failedRequests.push(`${r.method()} ${r.url()} -> ${why}`);
  });
  return log;
}

async function settle(page: Page) {
  await page.waitForTimeout(300);
  await page.waitForLoadState('load');
}

async function observe(page: Page, log: Log): Promise<Observation> {
  const now = JSON.parse((await page.evaluate(STATE)) as string);
  return { text: now.text, state: JSON.stringify([now, log.requests]) };
}

function newSuccessMessages(before: Observation | undefined, after: Observation) {
  const old = new Set((before?.text ?? '').split('\n').map((l) => l.trim()));
  return after.text.split('\n').map((l) => l.trim()).filter((l) => l && !old.has(l) && SUCCESS.test(l));
}
"""


def spec(cases: list, base_url: str, title: str) -> str:
    """One runnable .spec.ts file with a describe block per section of the site."""
    parts = urlsplit(base_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    signed_in = [c for c in cases if AUTH_PRECONDITION in (c.preconditions or [])]
    out = [
        f"// {_line(title)}",
        "// Generated by TestPilot. To run it:",
        "//   1. npm init playwright@latest        (once, in an empty folder)",
        "//   2. save this file as tests/testpilot.spec.ts",
        f"//   3. BASE_URL={_line(origin)} npx playwright test testpilot.spec.ts",
    ]
    if signed_in:
        out += [
            "// Signed-in tests read a login you record yourself (it stays on your machine; never commit auth.json):",
            f"//   npx playwright codegen --save-storage=auth.json {_line(origin)}",
        ]
    out += [
        "// A switched-off test in TestPilot may send data or change an account: read it before running it.",
        "import { test, expect, type Page } from '@playwright/test';",
        "",
        f"const RECORDED = {_s(origin)};",
        "const BASE_URL = process.env.BASE_URL ?? RECORDED;",
        f"const BAD_TEXT = {_s(BAD_TEXT_JS)};",
        f"const STATE = {_s(STATE_JS)};",
        f"const SUCCESS = new RegExp({_s(SUCCESS_RE.pattern)}, 'i');",
        _HELPERS,
        "test.use({ viewport: { width: 1280, height: 800 } });",
        "",
    ]
    groups: dict[tuple[str, bool], list] = {}
    for case in cases:
        groups.setdefault((section_of(case.start_url), AUTH_PRECONDITION in (case.preconditions or [])), []).append(case)
    for (section, auth), members in groups.items():
        out.append(f"test.describe({_s(section + (' (signed in)' if auth else ''))}, () => {{")
        if auth:
            out += ["  test.use({ storageState: process.env.TESTPILOT_AUTH ?? 'auth.json' });", ""]
        for case in members:
            if not case.enabled:
                out.append(f"  // {_line(case.key)} is switched off in TestPilot, so it is skipped here too.")
                block = _test(case, "  ")
                out += [line.replace("test(", "test.skip(", 1) if line.startswith("  test(") else line for line in block]
            else:
                out += _test(case, "  ")
        out += ["});", ""]
    return "\n".join(out)
