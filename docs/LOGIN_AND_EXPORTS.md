# Saved logins, full-site crawl, test sheet, analytics and Playwright export

Added 2026-12-04, pulled ahead of the vault and test-management phases of the [roadmap](TECHNICAL_ROADMAP.md).

## Testing pages behind a sign-in
1. Project → **Login** tab → *Open login browser* (optionally with the sign-in page's address).
2. Click on the picture, type in the box above it, sign in.
3. *I'm logged in, save it*. Saving is refused while a password field is still on screen.
4. **Explore again**, generate tests, run.

* What is kept: cookies and web storage, encrypted (Fernet, key derived from `INTERNAL_AUTH_SECRET`) in `storage/sessions/`. The password is never stored. *Forget saved login* deletes it; so does deleting the project.
* Cookie values (8+ characters) and storage values (12+) are replaced by `[redacted]` in page inventories, step results, logs and everything built from them. Screenshots are pictures of your signed-in pages and are not redacted.
* Pages behind the login are not sent to the AI model (planning, journeys, automatic bug analysis). Asking for analysis of one bug yourself still sends that bug.
* Behind the login only links and navigation controls are clicked, and form and button tests are generated **switched off**. `AUTH_ALLOW_ACTIONS=true` lifts this; use a test account.
* An expired login fails the job with a message; without a saved login, signed-in tests are *skipped*.

Not covered: sign-in providers that refuse automated browsers, logins that need a WebSocket (`EGRESS_ALLOW_WEBSOCKETS`), passkeys and hardware keys, file pickers. Only one login (one role) per project.

## How far the crawl goes
`CRAWL_MAX_PAGES=500`, `CRAWL_MAX_DEPTH=20`, `JOB_TIMEOUT_SECONDS=14400`: ceilings so an endless site still stops; the log says how many addresses were left. Addresses that differ only in `?query` or `#fragment` count as one page, so hash-routed single-page apps are **not** fully covered. A large site produces thousands of tests, and each failure is run up to three times: expect hours.

## Outputs
| Where | What |
|---|---|
| Project → Test cases / Analytics, run page, Reports | Excel workbook: Dashboard, Sections, Test Cases, Execution Log, Defects, Test Script, Lists & Setup, Guide |
| Project → Analytics | Results by section, category, severity and run |
| Same places, and each test case or result | Playwright `.spec.ts` (also inside the HTML report) |

A *section* is the first part of a page's address. Owner, build and environment details TestPilot does not know are left empty.

Playwright: accessibility audits are exported as `fixme` (they need `@axe-core/playwright`). Signed-in tests need a login you record yourself (`npx playwright codegen --save-storage=auth.json <url>`).

## Verified (2026-12-04)
* `tests/test_login_and_exports.py`: real-browser sign-in, signed-in crawl and run; the session secret appears in no API response, report, workbook or database file.
* The workbook's 230 formulas recalculated with `pycel` match the stored values. **Not opened in Excel or LibreOffice** (neither is installed here).
* Exported spec run with `@playwright/test` against the fixture site: same pass/fail as TestPilot on every exported test, anonymous and signed in; type-checks with `tsc --strict`.
* Login, site map, analytics and exports clicked through in a real browser; no horizontal overflow at 390 px.
* 320 backend tests pass (run twice); rules benchmark unchanged (13/14, no false findings).
