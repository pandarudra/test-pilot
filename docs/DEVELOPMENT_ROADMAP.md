# Development roadmap

## Done: MVP vertical slice (this iteration)

The seven-day plan was collapsed into one working vertical slice, as the brief allowed. Each item below has a test or was checked in a real browser (see [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)).

| Plan day | Delivered |
|---|---|
| 1 Foundation and browser | Repo audit, docs, FastAPI `app/` package, agent-browser adapter on system Chrome, capability-based engine selection, URL guard, UI shell |
| 2 Explorer | Bounded BFS, normalization, duplicate-content skip, element inventory with stable selectors, a11y tree and axe audit, screenshots |
| 3 Tests | Step allowlist schema, rule-based planner, executor, 10 assertion types |
| 4 Bugs | Console/network/HTTP/overflow/validation/a11y detection, classification, severity, fingerprint de-dup, evidence |
| 5 AI | Provider-independent LLM client, AI planner with validation, failure analysis (not yet run against a live provider) |
| 6 UI and reports | 15 routes, live SSE progress, bug triage, HTML/PDF reports |
| 7 Integration | Background jobs with cancel/timeout, e2e suite against a controlled fixture site; auth and deployment not done |

## Next: in priority order

1. **Verify the AI path live.** Add the Gemini or NVIDIA key to `backend/.env`, generate with AI on the fixture site, and check the rejection rate and analysis quality. Tune prompts.
2. **Verify on Supabase.** Set `DATABASE_URL`, run `alembic upgrade head`, run the e2e suite against it.
3. **Teams and sharing.** Accounts and per-user projects exist; add organisations, invitations and shared projects, and roles.
4. **Browser egress proxy.** Route Chrome through a filtering proxy so subresources obey the SSRF policy too.
5. **External link checks.** HEAD/GET through the URL guard, reported as navigation bugs with lower severity.
6. **Authenticated sites.** Use agent-browser's `auth` vault and `state save/load` so explorations can log in. Credentials are stored encrypted, never in test steps.
7. **Worker queue.** Move `jobs.py` to arq/RQ + Redis (or Supabase queues) when more than one API process is needed.
8. **Object storage.** Supabase Storage for evidence; `storage.py` is the only module to change.
9. **More engines.** Install and verify Lightpanda for exploration and Firefox for cross-browser runs; optional cloud provider adapters.
10. **Traces and video.** `trace start/stop` and `record` (ffmpeg) as evidence for failed tests.
11. **Scheduling and CI.** Scheduled runs, a CLI/GitHub Action that fails a build on new high-severity bugs, and run-to-run diffs.
12. **Agentic exploration.** Let the LLM drive multi-step journeys through the snapshot → act → re-snapshot loop, still behind the action allowlist and with deterministic verification.

## Explicitly not planned

- Microservices: the modular monolith is enough at this scale.
- Letting an LLM decide pass/fail.
