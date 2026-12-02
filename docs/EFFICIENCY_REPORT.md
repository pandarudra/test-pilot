# TestPilot efficiency report

Measured 2026-12-02 on the code at commit `085bc24`. Benchmark: [`backend/tests/bench`](../backend/tests/bench) (reproducible; ground truth in `GROUND_TRUTH.md`).

## 0. Update after the fixes (2026-12-02)

Same benchmark, same method, plus a clean control page that must produce no findings.

| | Before | After, no AI | After, with AI journeys |
|---|---|---|---|
| Planted defects found | 9 of 14 | **13 of 14** | **14 of 14** |
| Technical defects | 8 of 8 | 8 of 8 | 8 of 8 |
| Behavioral defects | 1 of 6 | 5 of 6 | 6 of 6 |
| Findings on the clean control page | n/a | 0 | 0 |
| Duplicate reports for one root cause | 2 | 0 | 0 |
| Findings not matching a planted defect | n/a | 0 | 0 |
| Explore + generate + run | 37 s | 50 s (57 tests) | about 20 min (73 tests) on a slow free model |

What changed, by gap:

| Gap | Fix | Status |
|---|---|---|
| G1 "no crash" is not "right result" | Every button click is followed by an "did anything observable change?" check. No change is **not a bug**: it becomes a *question* ("what should 'Add Gadget' do?") with a proposed behavior. You answer it (it becomes a bug) or mark it "works as intended" (later runs pass). Listed in the UI and in a "Questions for you" section of the report. Also new: broken-text check (`undefined`, `NaN`, `[object Object]`, `{{ }}`), and an empty or invalid form must not show "thank you / sent". | done (D02, D04, D09, D10) |
| G2 No multi-step journeys | The AI drives the browser one validated step at a time, and the run is saved as a plain deterministic test (replays cost no LLM calls). The AI may only flag text that is literally on the page; that becomes a question, not a bug. | done, but slow and model-dependent (D06) |
| G3 Discovery stops at links | Safe buttons are clicked while exploring; with `EXPLORE_SUBMIT_FORMS=true` forms are submitted with sample data. Two different 404 pages are no longer merged. | done (found `/account.html`) |
| G4 AI client | Every network failure becomes a readable error, one retry, retired-model hint, and Settings warns when the configured model is gone. | done |
| G5 Duplicate bugs | One root cause is one bug (overflow across viewports; a form that accepts input across several tests). | done |
| G6 Not covered | Unchanged: external links, performance, visual regression, cross-browser, authenticated areas, SPAs, dropdowns and checkboxes in journeys, flake re-runs. | open |

Honest limits of the new numbers:

- Still one site that I wrote, one run per mode. The control page and the "unmatched findings" count guard against false alarms, but real sites will be messier. The next step is more benchmark sites.
- The cart-total defect (D06) is surfaced as a **question**, not a bug, by design: the AI's judgement is never a verdict. The same holds for D02 and D04.
- AI journeys depend on the model. On the free `nemotron-3.5-lightning` endpoint each step took roughly a minute, so recording is capped by `JOURNEY_BUDGET_SECONDS` (3 journeys fit in the budget on this run; a slower day may yield fewer). The AI-planned one-shot tests added no new findings, as before; the journeys are what added value.
- **Model.** The old `.env` model (`meta/llama-3.3-70b-instruct`) is retired. Timed on the real journey prompt, `minimaxai/minimax-m3.1-flash` answered in about 2 s with valid JSON and caught the `$0` total; `nemotron-3-nano-omni` took about 7 s; `mistral-large-4` 44-69 s; `kimi-k3.1-pro` and `nemotron-3-ultra` 110-150 s with timeouts. `.env` now uses minimax-m3.1-flash. The NVIDIA page marks it \"for research and development only\" and none of the model pages state that the hosted API is free (it is a trial), so check the terms before using it commercially.
- **With that model the full AI benchmark takes about 7 minutes** (down from about 20), recall 14 of 14, 0 false bug reports. A few extra low-severity *questions* come from the AI's own guesses about the login and 404 pages (consequences of defects already reported); they are questions, not bugs.
- The free endpoint rate-limits (HTTP 429): the AI client now waits and retries up to three times. Before that fix one rate-limited call silently ended journey recording.
- The new UI screens (answer panel, questions filter) type-check and lint clean, but I did not click through them in a browser.

---

## 1. Verdict (original measurement, before the fixes)

TestPilot already replaces the **repetitive, mechanical part** of manual QA, quickly and without false alarms. It does **not yet replace a tester** for the question you care about: *"does the button actually do what it should?"*

| Question | Answer |
|---|---|
| Speed | 7-page site: explore 3.7 s, generate 44 tests instantly, run them in 32 s. About 0.7 s per check. |
| Technical defects (broken links, JS errors, failed API calls, overflow, accessibility) | **8 of 8 found** |
| Behavioral defects (button does nothing, wrong result, wrong text, form lies about success) | **1 of 6 found** |
| All planted defects | **9 of 14 (64%)** |
| False alarms | **0** (every reported bug was a real defect) |
| Duplicate reports for one root cause | 2 of 11 reports (overflow at 375 and 768 px; login empty-submit and invalid-email) |
| AI test planning | Broken on the current `.env`. When fixed, it found **0 extra defects** and made the run 11× slower. |

The strong part is real, and it is the part that saves money: a human needs roughly an hour and a half for those checks (assumed, see 3.2) and TestPilot needs under a minute. The weak part is that every test checks *that nothing crashed*, not *that the right thing happened*. A site where every button silently does nothing passes almost all of TestPilot's checks.

## 2. How this was measured

1. Wrote a held-out buggy site with 14 planted defects (6 behavioral, 8 technical). The existing `fixture_site` could not be used: it was built alongside the rules, so scoring against it is circular.
2. Ran the real pipeline end to end (create project, explore, generate, run, bugs) with the same engine and Chrome the product uses.
3. Mapped each reported bug to a planted defect.

Limits of this number, stated plainly:

- One site, 14 defects, one run per mode. Treat 64% as indicative, not as a benchmark of real-world recall.
- I wrote both the site and the scoring, after reading the rules. I tried to plant realistic defects, but some bias toward things I knew the tool could or could not see is possible.
- No flakiness measurement (repeat runs), no real-world sites, no cross-browser.

## 3. Results

### 3.1 Per-defect

| ID | Defect | Found | By what |
|---|---|---|---|
| D01 | Broken hero link (404) | ✅ | link test + HTTP assertion |
| D02 | Dead newsletter button | ❌ | button test passed: visible, enabled, no JS error |
| D03 | Image alt, contrast | ✅ | axe |
| D04 | "Add Gadget" does nothing | ❌ | button test passed |
| D05 | Unlabelled `<select>` | ✅ | axe |
| D06 | Cart total stays $0 | ❌ | no test adds an item and then looks at the cart |
| D07 | Checkout throws | ✅ | button test, console error |
| D08 | Login accepts empty credentials | ✅ | empty-submit test (URL changed). Reported twice and with a confusing title. |
| D09 | "Hello, undefined" text | ❌ | page was never visited by a test; and nothing scans text for it |
| D10 | Contact form says "sent" when empty | ❌ | empty-submit test passed: the field *is* invalid in HTML terms, so the check is satisfied while the page lies to the user |
| D11 | Mobile and tablet overflow | ✅ | responsive tests (reported as 2 bugs) |
| D12 | Unnamed accordion button | ✅ | axe |
| D13 | API 500 on load | ✅ | failed-request assertion |
| D14 | Broken footer link | ✅ | link test |

### 3.2 Time and cost (assumptions flagged)

Measured: explore 3.7 s, run 44 tests in 31.9 s. LLM: 15 tests planned in 70 s, 11 analyses on top (not graded for quality).

Assumed, not measured: a manual tester spends about 2 minutes per equivalent check and about 10 minutes writing up each bug with screenshot and steps, at 20 to 25 USD/hour.

| | Manual (assumed) | TestPilot (measured) |
|---|---|---|
| 44 checks | ~1.5 h | 32 s |
| 11 bug write-ups with evidence | ~1.8 h | automatic |
| Cost for this 7-page site | ~65-85 USD | ~0 (LLM free tier) |

The saving is real but applies only to the checks TestPilot can do. At 64% recall you still need a person for the other 36%, and that 36% is the part most likely to hurt a user. The honest claim today is *"cuts the cost of regression smoke testing"*, not *"replaces QA testers"*.

## 4. Gaps, ranked by what blocks your goal

### G1. Tests check "no crash", not "right result" (blocks the goal)

`_button_tests` in `planner/rules.py` asserts visible, enabled, click, no console error, no failed request. A dead button passes. The rules never emit `assert_text_visible`, even though the assertion exists. Missed: D02, D04, D10.

### G2. No multi-step journeys (blocks the goal)

Every test starts from a fresh page load of one `start_url` (`executor/runner.py`), and state is not carried between tests. The AI planner can only use selectors that exist on the start page (`validate_ai_test`), so it cannot plan "add item, open cart, check total". Missed: D06, and any real flow such as signup, checkout or search.

### G3. Discovery stops at links

The crawler follows only `<a href>`. It never submits forms or clicks buttons to reach new states, and has no login. `/account.html` (behind the login form) was never inventoried, so D09 could not be tested. Sites that navigate with buttons or client-side routes (SPAs) are not explored. That last point is from reading the code; I did not test an SPA.

Also: the duplicate-content check treats two different 404 pages as one, so only the first broken link is listed under Pages (the second is still caught by its link test).

### G4. AI path is broken on the current configuration, and fails badly

- `LLM_MODEL=meta/llama-3.3-70b-instruct` reached end of life on 2026-08-26. The call returns HTTP 410 and the UI shows `ai_error`, with no hint that the model is gone.
- A slow model (`mistral-large-4-1t`) hit the 90 s timeout and `httpx.ReadTimeout` escaped the generate endpoint. Only `LLMError` is caught (`planner/service.py:56`), so the user would get a 500, not a message.
- With `nvidia/nemotron-3.5-lightning-30b-a3b`: 15 tests planned, 0 rejected by validation, 0 new defects, 12 of 15 passed trivially. The AI tests repeat the rule tests (navigation clicks, button clicks) and assert nothing about outcomes. The run took 355 s versus 32 s without them; I did not diagnose why.
- AI failure analysis did run on all 11 bugs. I did not grade its content.

### G5. Noise in the bug list

One root cause becomes several bugs (overflow per viewport, two login tests). A reviewer sees 11 bugs for 9 defects. Minor, but it erodes trust at scale.

### G6. Not covered at all

External links, performance (the `performance` category exists but no test emits it), visual regression, cross-browser (Chrome only), file upload, keyboard-only flows, email or SMS steps. Flakiness handling (retry, re-run to confirm a failure) does not exist, so on slower real sites some failures will be timing noise.

## 5. How to close the gaps

Ordered by value for "replace manual QA", with the defect each step would have caught in this benchmark.

| # | Change | Closes | Size |
|---|---|---|---|
| 1 | **Fix the AI client**: catch all `httpx` errors as `LLMError`; at startup or on the Settings page call `/models` and warn when the configured model is missing; retry once. | G4 | small (hours) |
| 2 | **"Did anything happen?" oracle** for every click: snapshot URL, DOM text, `aria-*`, storage and network count before and after. No observable change means a *suspected dead control* (separate low-confidence tier, to avoid false alarms on analytics-only buttons). | D02, D04 | small to medium |
| 3 | **Bad-text scan** on every page and after every action: `undefined`, `null`, `NaN`, `[object Object]`, `{{`, `$0.00` next to items. Cheap and deterministic. | D09 | small |
| 4 | **Form outcome oracle**: after an empty or invalid submit, fail if a success message appears (`role=status/alert`, text matching "thank", "sent", "success") or the URL leaves the page; after a valid submit, require some visible feedback. Replaces the HTML-validity-only check. | D10, tightens D08 | medium |
| 5 | **Stateful scenarios**: an ordered list of steps sharing one browser state across pages, validated against the page the browser is on *now* (snapshot, act, re-snapshot), not only the start page. The LLM proposes the goal and the expected outcome ("cart total shows the item price"); the engine verifies it deterministically. This keeps the "AI plans, engine verifies" rule. | D06, all journeys | large (the main project) |
| 6 | **Deeper discovery**: click safe buttons and submit forms with sample data on an opt-in staging project; support login through the `auth` vault; record client-side route changes; key duplicate detection on URL for 4xx and 5xx pages. | D09 reachability, SPAs, authenticated areas | large |
| 7 | **Collapse duplicate bugs by root cause** (page + element, not viewport or test). | G5 | small |
| 8 | **Flake control**: re-run a failed test once before filing; mark as flaky if it flips. | trust on real sites | small to medium |
| 9 | **Make the benchmark permanent**: add 2 or 3 more benchmark sites, run each 3 times, print recall, false alarms and time in `make bench`, and run it in CI. Then every change above shows up as a number. | measurement | small |

Suggested order: 1, 3, 7, 9 (days), then 2 and 4, then 5 and 6. Steps 2, 3 and 4 alone should move this benchmark from 9 to about 12-13 of 14 without any LLM (D02, D04, D09, D10). I have not built or tested them, so treat that as an estimate.

## 6. What would change this verdict

- If you test mostly marketing or content sites, today's recall is already close to what you need. Behavioral bugs matter less there.
- If you test web apps (carts, dashboards, forms that save data), steps 2, 4, 5 and 6 are what make the tool worth paying for. Without them it is a good smoke test, not a QA replacement.
