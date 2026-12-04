# Run report formats

Milestone 2, 2026-12-03. A finished run can be exported as **JSON** (versioned, machine contract) and **JUnit XML** (for CI dashboards). Both are built from the same in-memory `Report`, so they cannot disagree.

| Format | Endpoint | Scope |
|---|---|---|
| JSON | `GET /api/runs/{run_id}/report.json` | `reports:read` |
| JUnit XML | `GET /api/runs/{run_id}/report.junit.xml` | `reports:read` |

A run that is still `queued` or `running` answers `409` (a partial report that looks final would be dangerous). Other users' runs answer `404`; a project-bound token sees only its project's runs.

Machine-readable schema: [report.schema.json](report.schema.json) (JSON Schema, generated from the models in `backend/app/reports/schema.py`; regenerate with `cd backend && uv run python -m tests.report_fixtures`). Examples (generated from fixed fixtures, byte-for-byte reproducible): [passed](examples/passed.json), [failed](examples/failed.json), [flaky](examples/flaky.json), [infrastructure_error](examples/infrastructure_error.json).

## Versioning

`schema_version` is `"MAJOR.MINOR"`, currently `"1.0"`.

- Adding an optional field: no change of version.
- Removing, renaming or changing the meaning of a field: new major version; the old one is announced here first.
- Consumers should accept a known major version and ignore unknown fields. (The CI script refuses an unknown major rather than guess.)

The output is **deterministic**: no export timestamp, object keys and test lists in a stable (natural) order, so the same run exports to identical bytes and diffs cleanly. Lone surrogate characters in scraped text are replaced so the file is always valid UTF-8.

## JSON structure

```
schema_version  "1.0"
generator       { name: "TestPilot", version }
project         { id (public UUID), name, base_url }
run             { id, status, verdict, started_at, finished_at, duration_ms, error }
environment     { browser: {engine, headless}, flake_retries,
                  egress: {filtering_proxy, private_targets_allowed, websockets_allowed} }
summary         { total, executed, not_run, passed, failed, flaky, errors, needs_review, skipped,
                  defects: {confirmed, suspected, flaky, needs_clarification, by_severity{}} }
suites[]        { name (category), totals{}, tests[] }
   tests[]      { key, title, category, priority, start_url, final_url, status, reproducibility,
                  duration_ms, failed_step, message,
                  attempts[]   { number, status, failed_step, error, duration_ms },
                  assertions[] { index, action, description, status, detail },
                  defect_id,
                  evidence     { screenshot, console_errors[], network_failures[] } }
defects[]       { id, title, category, severity, status, classification, confidence, test_key,
                  affected_url, description, reproduction_steps[], occurrences, first_seen, last_seen,
                  evidence { screenshot, console_logs[], network_logs[] } }
infrastructure  { run_incomplete, errors[ {test_key, message} ] }
```

Models reject unknown fields on our side (`extra="forbid"`), so a typo in the exporter fails a test instead of shipping.

### Key fields

**`run.status`**: the job's lifecycle: `queued`, `running`, `completed`, `failed` (the job crashed), `cancelled`, `timed_out`.

**`run.verdict`**: one word a CI gate can use. Derived, not stored:

| verdict | when |
|---|---|
| `passed` | finished, no failed test, and at least one test passed (flaky and `needs_review` tests do not change it; read `summary.flaky`) |
| `failed` | at least one test failed and none passed |
| `partially_failed` | some failed, some passed |
| `infrastructure_error` | the job crashed (`status = failed`), or every test errored and none passed |
| `timed_out`, `cancelled` | the run was stopped; `summary.not_run` says how many tests never ran |

**`test.status`**: `passed`, `failed` (the check failed: a defect candidate), `flaky` (failed, then passed when re-run from a clean browser), `error` (**infrastructure**: TestPilot could not execute the test: browser crashed, page never opened; it says nothing about the site), `skipped`, `needs_review` (nothing proven either way; a person has to look).

**`test.reproducibility`**: `reproducible` (failed on every attempt), `intermittent` (mixed), `inconclusive`, `infrastructure`, or `null` when it was never re-run.

**`defect.classification`** and **`confidence`**: how much to trust a finding.

| classification | meaning | typical confidence |
|---|---|---|
| `confirmed` | re-ran from a clean browser and failed every time | high (computed from attempts) |
| `suspected` | failed, but could not be re-verified | lower |
| `flaky` | failed once, passed on re-run | low (≤ 0.3 in the examples) |
| `needs_clarification` | a *question* for a person; **not** a defect | `null` |
| `works_as_intended` | a person said this is expected | — |

`confidence` is computed from reproducibility, not asked of an LLM. A CI gate should use `classification`, not `confidence`, to decide; confidence is for ranking and display.

**`summary.errors` vs `summary.failed`**: never mix them. `failed` is the *site* being wrong; `errors` is *TestPilot* failing to find out. `infrastructure.errors[]` lists the latter with messages; `infrastructure.run_incomplete` is true if the run was cancelled, timed out, crashed, or any test never ran.

**Evidence** paths are relative to the API base URL (`/evidence/runs/12/TC-001.png`) and fetchable with the same token (`runs:read`). Nothing is inlined, so the report stays small and contains no binary data. Console and network text comes from the page under test: treat it as untrusted text (it is escaped in JUnit/HTML; JSON consumers must escape it themselves before putting it in HTML).

## JUnit XML

Root `<testsuites>`, one `<testsuite>` per test category, one `<testcase>` per test (`classname="testpilot.<category>"`, `name="<key> <title>"`). A `<properties>` block carries `testpilot.schema_version`, `run_id`, `project`, `base_url`, `run_status`, `verdict`, `flaky_tests`, `flake_retries`. Every test case has a `<system-out>` with its steps, attempts, final URL and screenshot path; attempt-level detail is in `<stackTrace>` where it applies.

### How TestPilot results map

| TestPilot | JUnit | Why |
|---|---|---|
| `passed` | plain `<testcase>` | |
| `failed` | `<failure type="ConfirmedDefect">` or `type="SuspectedDefect">`, message = what failed | counted in `failures`. The type tells reproduced from unverified |
| `flaky` | `<testcase>` **without** failure, with `<flakyFailure type="FlakyFailure">` and `<stackTrace>` of the failing attempt | the Maven Surefire convention (also understood by Jenkins, GitLab and most reporters). It is **not** a clean pass: dashboards that understand it show "flaky", and the failing attempt is visible. Not counted in `failures`, so a flaky test does not fail a build on its own; gate on it explicitly (`--fail-on-flaky`) |
| `error` (infrastructure) | `<error type="InfrastructureError">` | counted in `errors`, so "TestPilot broke" is distinguishable from "the site is wrong" (`failures`) |
| `needs_review`, `skipped` | `<skipped message="…">` | nothing was proven either way |
| run cancelled, timed out, crashed, or tests never ran | one extra testcase `testpilot.run` with `<error type="IncompleteRun">` | a partial run can never look like a green build |

A report with no tests is still valid XML (`<testsuites tests="0">` with one empty suite) and valid JSON. In practice TestPilot refuses to *start* a run with no enabled tests (`409 No test cases to run`), which the CI script reports as exit 3, so an empty project cannot pass a build by accident.

Child element order inside `<testcase>` is `failure`, `flakyFailure`, `skipped`, `error`, `system-out`. That order is valid against both the Jenkins `junit-10.xsd` and the Maven Surefire `surefire-test-report.xsd` (both are in `backend/tests/schemas/` and the export tests validate real output against them, including a 5 000-test report, XML special characters, emoji and other Unicode, control characters, and a lone surrogate).

Text is XML-escaped; characters XML 1.0 forbids (most control characters, lone surrogates) are replaced with U+FFFD; very long messages and bodies are truncated with `…` in the JUnit (the JSON keeps the full text).

## Using the reports

```bash
# is the build healthy? (the CI script does this for you)
jq '.run.verdict, .summary.defects.confirmed, .summary.flaky, .infrastructure.run_incomplete' testpilot-report.json

# confirmed defects with severity
jq -r '.defects[] | select(.classification=="confirmed") | "\(.severity)\t\(.title)\t\(.affected_url)"' testpilot-report.json

# tests that need a person
jq -r '.suites[].tests[] | select(.status=="needs_review") | .key' testpilot-report.json
```

Do **not** treat `run.verdict == "passed"` as "no problems": a flaky-only run is `passed` with `summary.flaky > 0`, and `needs_review` tests do not change the verdict. Read the summary.

## Compatibility notes

- Validated against `junit-10.xsd` (Jenkins xUnit/JUnit plugin) and `surefire-test-report.xsd`. Not tested against every CI product; GitHub's JUnit reporters (`mikepenz/action-junit-report`, `dorny/test-reporter`) and GitLab read the common subset (`testsuite`, `testcase`, `failure`, `error`, `skipped`). `flakyFailure` is understood by Jenkins and GitLab; reporters that ignore it show the test as passed, with the attempt details still in `system-out`.
- Time values are seconds with milliseconds. `timestamp` is the run's start in UTC.

## Changes within 1.0

- 2026-12-04: `environment.egress.os_isolated` (boolean or null, optional). `true`: the browser had no network except the filtering proxy (Linux namespaces). `false`: it ran without that layer. `null`: the run predates the record.
