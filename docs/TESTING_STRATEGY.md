# Testing strategy for TestPilot itself

2026-12-03. How we prove the product works, and how we keep the proof honest. Terminology follows ISO/IEC/IEEE 29119 loosely (test level, test type, test basis); this is a working strategy, not a certified process.

## 1. Levels and what exists

| Level | Scope | Today | Command |
|---|---|---|---|
| Unit | Pure logic: URL guard, schemas, classification, dedup, planner rules, LLM client with mocked transport | 30 functions in `test_unit.py`, 9 in `test_auth.py`, 8 in `test_pagination.py` (59 collected cases with parametrization) | `cd backend && uv run pytest tests -q` |
| Integration | API + DB + real `agent-browser`/Chrome against `tests/fixture_server.py` | 4 in `test_e2e.py` | same |
| Contract | Frontend types vs API schemas | by `tsc`; no generated contract test | `cd frontend && npx tsc --noEmit` |
| Static | `ruff`, `eslint`, `tsc` | clean | `make test` |
| System / UI | Driving the real UI in a browser | manual, documented in IMPLEMENTATION_STATUS | each milestone repeats it (§4) |
| Benchmark | Detection quality on apps with planted defects | 1 site, `tests/bench` | `drive.py rules\|ai` |

Baseline 2026-12-03 (before M1): `ruff` clean, 59 passed in 58.6 s. After M2: **290 passed in about 2.5 minutes**, `ruff`, `tsc`, `eslint` clean.

### Security and CI suites added in M2

| Suite | Cases | What it proves | Needs |
|---|---|---|---|
| `test_egress.py` | 128 | address policy (v4/v6, mapped, NAT64, metadata, encodings via the real resolver), proxy behaviour (CONNECT/http, rebinding, redirects, smuggling attempts, WebSocket, limits, idle, fail-closed, audit without secrets) | nothing external: controlled local servers, **mocked DNS** |
| `test_egress_browser.py` | 10 | real Chrome → proxy → sockets with a hostile page; popups, navigations, downloads, flags on the real process, restart, dead proxy, cancelled launch cleanup | Chrome + `agent-browser`; skipped if absent |
| `test_tokens.py` | 27 | isolation, project binding, scopes on every route, expiry, revocation, rotation grace, throttling, concurrency, no secret in logs | — |
| `test_export.py` | 30 | JSON Schema, Jenkins and Surefire XSD validation, escaping, Unicode, 5 000 tests, empty/partial runs, determinism, endpoints | `jsonschema`, `xmlschema` (dev only) |
| `test_ci_cli.py` | 20 | policy table; the CLI against a real server and Chrome for every exit code, cancellation by SIGTERM, no token in output | Chrome |

| `test_sandbox.py` (2026-12-04) | 23 | the runtime boundary: interfaces, unreachable hosts (also with Chrome's proxy flags removed), filesystem, processes, privileges, environment, no writable host path, symlink-safe file transfer, memory/CPU/PID/file caps, fail-closed, required/auto modes, PDF printing | Linux user namespaces + Chrome; **skips elsewhere**, so CI asserts first that the sandbox is available |

Security tests are **mutation-checked**: for the egress and cleanup tests the protection was removed once and the test confirmed to fail. Re-do this when changing the proxy, the Chrome flags or the policy. Never point a test at a real metadata service or at an address you do not own; the hostile page targets a listener the test itself starts.

Test infrastructure notes: each test has its own event loop, so `db_ready` disposes the engine afterwards (a pool queue bound to a dead loop breaks the next test). Tests that start browsers must leave no `tp-*` sessions (`test_no_browser_sessions_left_behind` guards this for the whole run).

### Dependency audit

`pip-audit` on the locked Python set and `npm audit` on the frontend run in CI on every push and weekly. Policy: [CI_INTEGRATION.md](CI_INTEGRATION.md#dependency-audit).

## 2. Rules for new work
1. Test first for logic that decides a verdict (classification, confidence, verdict, redaction, URL policy).
2. Anything that touches the browser gets an integration test against a fixture page that *demonstrates* the behaviour (a page that fails once; a page that reads a cookie).
3. Every new table: an ownership test. Every new output path: the canary-secret test (from M3).
4. A defect found in production or in review becomes a test before it is fixed.
5. No feature is marked complete in [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) or the coverage matrix without a named test.

## 3. Benchmark methodology (honest numbers)

**Today.** One self-authored 7-page shop with 14 planted defects and one clean page. Scoring regexes match the titles the engine generates. That makes it a *regression guard*: it can detect that something broke; it cannot estimate real-world recall.

**Target (M7).**
- Apps: e-commerce, SaaS dashboard, CMS, auth and permissions, complex forms, SPA, responsive. Each has its own `GROUND_TRUTH` listing defects by (page, kind, expected evidence).
- **Held-out**: at least two apps whose defects are planted by a person who has not read the planner rules, and which are not used for tuning. Results on them are reported separately and never used to adjust rules.
- Scoring maps a finding to a defect by page and defect kind (broken link, JS error, overflow, validation, …), not by title text.
- Every app is run ≥3 times per mode (rules, AI).
- Metrics: recall, precision, false-positive rate on clean controls, duplicate-finding rate, reproducibility (same findings across runs), flake rate (share of executions classified `intermittent`), wall time, LLM tokens and estimated cost, coverage by category.
- History is committed to `docs/benchmarks/` as JSON plus a table; CI fails on a drop in recall or any false confirmed defect.

**Rules against overfitting.** A planner rule may only be added with a unit test that uses a *new* fixture, and a benchmark delta is reported both with and without the rule. Findings that exist only because of one fixture's wording are rejected in review.

## 4. Per-milestone verification checklist
1. `ruff`, `pytest`, `eslint`, `tsc` green; new tests named in the milestone are present and fail without the change (run them once against the old code or by reverting the fix).
2. `alembic upgrade head` on a database holding old data, then `alembic check`.
3. Benchmark `rules` run; compare to the previous result file; any change in found/missed/false/duplicate is explained.
4. Real-browser walkthrough of every screen the milestone touches: open it, exercise each control, check loading/empty/error states at desktop and 390 px width.
5. Docs: status doc, coverage matrix and roadmap updated with measured numbers. Unmeasured numbers are labelled as estimates.

Verification for M2 specifically also required: the full browser → proxy → network path (not unit tests alone), `alembic upgrade head`/`check`/`downgrade base`/`upgrade head`, JUnit and JSON validation, every CI exit code, the token UI driven in a real browser, and the CLI run through the real Next.js gateway.

## 5. Things that cannot be fully automated (human-assisted workflows)
- Real assistive-technology evaluation (screen readers, voice control) and cognitive accessibility: the report lists these as "manual" per page.
- Visual judgement of a deliberate redesign: the baseline-approval UI is the human step.
- Business-rule correctness where no rule was supplied: findings become questions for the owner.
- Real-user performance (field data): lab measurements only, labelled as such.
- Penetration testing: out of scope; the security engine is passive and not a substitute.
- Third-party integrations (e-mail, SMS, payment): need test accounts or sandboxes the owner provides.
