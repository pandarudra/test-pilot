# CI integration

Milestone 2, 2026-12-03. Run a TestPilot project from a pipeline, wait for it, keep the reports, and fail the build for the right reasons.

Pieces:

| File | What |
|---|---|
| `ci/testpilot.py` | the CLI. Python 3.9+, standard library only (nothing to install) |
| `.github/actions/testpilot/action.yml` | GitHub composite action wrapping the CLI |
| `docs/examples/github-actions-testpilot.yml` | copy-paste workflow for your repository |
| [API_TOKENS.md](API_TOKENS.md) | creating the token |
| [api/REPORT_SCHEMA.md](api/REPORT_SCHEMA.md) | the JSON and JUnit files it downloads |

## Set up (GitHub Actions)

1. **Token.** TestPilot → Settings → API tokens → preset *CI runner*, limited to the project, 90 days. Copy it once.
2. **Secrets and variables** in the GitHub repository (Settings → Secrets and variables → Actions):
   - secret `TESTPILOT_TOKEN` = the token
   - variables `TESTPILOT_URL` (e.g. `https://testpilot.example.com`, or `https://…/api/tp` for the Next.js gateway) and `TESTPILOT_PROJECT` (the project's UUID, visible in its URL)
3. Copy `docs/examples/github-actions-testpilot.yml` to `.github/workflows/testpilot.yml` and adjust `fail-on` etc.
4. Make the TestPilot project's base URL point at the environment your pipeline just deployed (preview/staging). TestPilot tests the URL stored in the project; deploy first, then call the action.

Without GitHub: any CI that can run Python:

```bash
export TESTPILOT_TOKEN=...           # from the CI secret store
python3 ci/testpilot.py run --url https://testpilot.example.com --project <uuid> \
    --fail-on high --junit testpilot-junit.xml --json testpilot-report.json
echo $?
```

## What the job does

1. `POST /api/projects/{id}/runs` starts a run of all enabled tests (or `--test-case-ids`).
2. Polls `GET /api/runs/{id}` every `--poll` seconds (default 5) with retry/back-off on `429`/`502`/`503`/`504`, until the run is finished or `--timeout` passes.
3. On timeout, cancels the run on the server (so a stuck pipeline does not leave a browser running), then exits 4.
4. Downloads `GET /api/runs/{id}/report.junit.xml` and `report.json`, writes them to `--junit` / `--json`.
5. Applies your policy to the JSON report and exits with the code below. It prints a short summary and, on GitHub, writes a job summary and `::warning` / `::error` annotations.

The token needs exactly `runs:write` (start, cancel), `runs:read` (poll) and `reports:read` (download). Nothing else.

## Exit codes

| Code | Meaning | Typical cause |
|---|---|---|
| **0** | success | no confirmed defect over policy; flaky tests (if any) only warned |
| **1** | **test failure**: the site has confirmed defects over your policy | a real bug the engine reproduced |
| **2** | **unstable**: flaky tests found and `--fail-on-flaky` set | intermittent failure |
| **3** | **infrastructure failure**: TestPilot could not run the tests reliably | browser crashed, nothing could execute, API unreachable, token refused (401/403), project not found, run could not start |
| **4** | **timeout**: exceeded `--timeout` (run cancelled) | slow site or runner |
| **5** | **cancelled**: the run was cancelled by someone else | person pressed cancel; a newer push cancelled it |
| **64** | usage error | missing token/URL/project, bad option |

Precedence when several apply: cancelled → timeout → run-level infrastructure error → confirmed defects over policy → isolated tests that errored (3 unless `--infra warn`) → flaky.

**Application failures are never reported as infrastructure failures, or the reverse.** A site bug gives 1. An outage of TestPilot, an expired token or a crashed browser gives 3. The job never passes when TestPilot itself failed: with `--infra fail` (the default) any test that could not be *executed* turns an otherwise green build into a 3. `--infra warn` makes infrastructure problems a warning for teams that accept that trade-off; even then the run-level `infrastructure_error` is logged prominently, and cancellation and timeout still fail.

A "flaky" test (failed, then passed on re-run in a clean browser) is **not** a clean pass: it is in the JUnit as a `flakyFailure`, in the JSON as `flaky`, in the summary count and in a job warning. By default it does not fail the build; set `--fail-on-flaky` to make it exit 2. Note that the TestPilot run *verdict* for a flaky-only run is `passed`; consumers reading the JSON must check `summary.flaky`.

## Options

| Option (CLI) | Action input | Default | Meaning |
|---|---|---|---|
| `--url` / `TESTPILOT_URL` | `url` | — | TestPilot base URL |
| `--project` / `TESTPILOT_PROJECT` | `project` | — | project UUID |
| token from env `TESTPILOT_TOKEN` (`--token-env NAME` to rename the variable) | `token` | — | never accepted as an argument |
| `--fail-on` | `fail-on` | `any` | minimum severity of a confirmed defect that fails the build: `critical`, `high`, `medium`, `low`, `any`, `none` |
| `--fail-category` | `fail-category` | all | only defects in these categories (comma-separated, e.g. `functional,form`) fail the build |
| `--include-suspected` | `include-suspected` | off | also fail on defects that were not re-verified (`suspected`). Off by default: a single unreproduced failure is not a verdict |
| `--fail-on-flaky` | `fail-on-flaky` | off | flaky ⇒ exit 2 |
| `--infra fail\|warn` | `infra` | `fail` | see above |
| `--timeout` | `timeout` | 1800 s | max duration; exceeded ⇒ cancel + exit 4 |
| `--test-case-ids` | `test-case-ids` | all enabled | run a subset (internal ids) |
| `--junit`, `--json` | `junit-path`, `json-path` | `testpilot-junit.xml`, `testpilot-report.json` | where to write the reports |
| `--poll` | — | 5 | seconds between checks |
| `--allow-http` | — | off | send the token over plain `http` to a non-local host (don't) |

Action outputs: `exit-code`, `run-id`, `verdict`, `confirmed-defects`, `flaky`. The action uploads both report files as the `testpilot-report` artifact even when the job fails.

## Policies: recipes

| Goal | Options |
|---|---|
| Block merges on serious bugs only | `fail-on: high` |
| Block on any confirmed defect | `fail-on: any` (default) |
| Report only, never block on defects | `fail-on: none` (infrastructure still fails) |
| Block on checkout/forms bugs only | `fail-category: functional,form` |
| Treat flaky as failure on `main`, warning on PRs | `fail-on-flaky: ${{ github.ref == 'refs/heads/main' }}` |
| Don't block PRs when TestPilot is down | `infra: warn` (be sure that is what you want) |
| Hard cap on duration | `timeout: "900"` |

## Pull request guidance

- Run on `pull_request` against a **preview deployment** of the branch, not production. Tests click buttons and fill forms; use an environment where that is safe.
- **Forks:** GitHub does not give secrets to workflows triggered by pull requests from forks, so the job cannot authenticate. The example skips fork PRs. Do not "fix" that with `pull_request_target` plus a checkout of the fork's code: that is the classic way to leak secrets.
- Use `concurrency` with `cancel-in-progress: true` so a new push cancels the old run (the CLI turns the cancellation into exit 5 and cancels the run on the TestPilot server on SIGTERM).
- Mark the TestPilot job as a **required check** for the protected branch. Because infrastructure failure exits non-zero, a TestPilot outage blocks merges rather than silently skipping them; if that is too strict, use `infra: warn` consciously.
- Show results on the PR: the action writes a job summary. To get annotations per test, feed `testpilot-junit.xml` to a JUnit reporter (`mikepenz/action-junit-report`, `dorny/test-reporter`); examples are commented in the workflow.
- Keep `permissions: contents: read` (the job needs nothing else).

## Secrets handling

- The token lives only in the CI secret store. GitHub masks it in logs; the CLI also registers `::add-mask::` for it and replaces it with `***` in every message it prints, including error text.
- It is passed to the script **through the environment**, not on the command line, so it does not appear in process listings or shell expansion. The action maps every input to an environment variable for the same reason.
- The CLI does not follow redirects (a redirect would forward the `Authorization` header elsewhere) and refuses to send a token over plain `http` to anything but `localhost`/`127.0.0.1` unless `--allow-http`.
- Give the token the three scopes above, one project, and an expiry. Rotate with a grace period (see [API_TOKENS.md](API_TOKENS.md)).
- Reports contain the site's URLs, error messages and console output. Treat the uploaded artifact like build logs.

## Troubleshooting

| Output | Meaning |
|---|---|
| `TestPilot refused the API token (401): This API token has been revoked / has expired` | revoked or past expiry; create/rotate a token |
| `… (403): This API token cannot do that: it needs runs:write` | token lacks a scope |
| `not found (/api/projects/…/runs): check --project …` | wrong project id, or the token is limited to another project (answers 404 by design) |
| `TestPilot cannot start the run right now: …` (409) | a run is already active for the project |
| `Too many failed attempts` (429) | repeated bad tokens from this address; wait 5 minutes |
| exit 3 with "could not prepare or open …" | the site under test refused or timed out; check the environment was deployed before the job |
| `Egress policy blocked …` in the run log | the page under test tried to reach an internal address; see [SECURE_BROWSER_NETWORKING.md](SECURE_BROWSER_NETWORKING.md). If you are testing a private site, the operator must enable `ALLOW_PRIVATE_TARGETS` |

## Verification status

Verified locally (`backend/tests/test_ci_cli.py`): the policy function for every exit code, and the CLI against a real TestPilot server and real Chrome: exit 0, 1 (confirmed defect), 2 (flaky with `--fail-on-flaky`), 3 (broken browser, bad token), 4 (timeout, run cancelled on the server), 5 (cancelled by another user and by SIGTERM), 409 when busy, and a check that the token never appears in output. Also through the Next.js gateway with a token created in the UI.

**Not verified:** the workflow and composite action have not been executed on GitHub's runners (no GitHub access from the development environment); the YAML parses and the same CLI the action calls is what was tested. Run the example once on a throwaway branch before relying on it.

## The repository's own workflows

| Workflow | Runs on | What |
|---|---|---|
| `ci.yml` | `main`, pull requests, `ci-verify/**`, weekly, manual | ruff, migrations up/check/down/up, sandbox availability, SSRF and isolation tests, all tests with `BROWSER_SANDBOX=required`, dependency audit, eslint, tsc |
| `action-e2e.yml` | `ci-verify/**`, pull requests touching the action or CLI, manual | starts TestPilot inside the job and calls the composite action for exit codes 0, 1, 2, 3 (wrong project, revoked token, invalid token, unreachable server), 4 and 5; checks reports and that the token is not printed |

When a job calls the action more than once, give each call its own `artifact-name`.

To make TestPilot a merge gate: add the workflow from `docs/examples/github-actions-testpilot.yml`, then in GitHub branch protection require its `testpilot` job. TestPilot does not change repository settings.

## Dependency audit

| Set | Tool | Fails the build on |
|---|---|---|
| Python, locked runtime and dev packages | `pip-audit` over `uv export --frozen` | any known vulnerability (it has no reliable severity) |
| npm production dependencies | `npm audit --omit=dev --audit-level=high` | high or critical |
| npm, everything | `npm audit` | nothing; the report is in the log |

An accepted exception is added to the workflow (`pip-audit --ignore-vuln <id>`, or an `overrides` entry in `package.json`) with a comment giving the reason and a review date.
