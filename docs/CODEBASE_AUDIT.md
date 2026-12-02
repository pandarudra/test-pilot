# Codebase audit

Audit of the repository as found on 2026-12-01, before TestPilot was implemented. Each row gives what existed, the problem, its impact, what was done, and whether it was fixed now or deferred.

## Summary

The repo was a fresh scaffold: a FastAPI app with one health route and an unmodified `create-next-app` frontend. It had no database, browser automation, Docker, Redis, workers or tests. `docs/DESIGN.md` (a Figma-inspired visual language) was the only product artifact, and it was adopted for the UI. Since almost nothing existed, "preserve working functionality" applied to the health endpoint, the Makefile workflow, the `uv` project and the Next.js 16 configuration.

## Frontend

| Area | Found | Problem / impact | Action | When |
|---|---|---|---|---|
| Framework | Next.js 16.4.6, React 19.3, Tailwind 4.3.3, TS strict, `cacheComponents`, `partialPrefetching`, `experimental.agentFeedback` | Next 16 has breaking changes: under Cache Components, `useParams`/`usePathname` suspend on dynamic routes and the build fails without `<Suspense>` | Kept the config. Read the bundled docs; dynamic routes render client views inside Suspense; nav uses a Suspense fallback | Fixed |
| Pages | Default starter `app/page.tsx` | No product UI | 15 routes built | Fixed |
| `proxy.ts` | Example that redirects `/about/*` to `/home` | Dead example code; would redirect real routes | Deleted | Fixed |
| Components / state | Empty `components/`, `lib/` | — | `components/ui.tsx` design primitives; `lib/api.ts` typed client + hooks; no state library needed | Fixed |
| API integration | None | — | Typed fetch client, `useApi`, SSE `useJobStream`; types mirror backend schemas | Fixed |
| Loading/error/empty states | None | — | Shared `Loading`, `ErrorState` (with retry), `Empty` used on every page | Fixed |
| Responsive / a11y | Starter only | — | Mobile-first layouts (checked at 390 px, no horizontal overflow); labelled inputs, `aria-current`, `aria-live`, progressbar roles | Fixed |
| Design tokens | `DESIGN.md` names tokens but has no hex values | Implementers must guess | Tokens defined in `globals.css`; Geist stands in for the proprietary figmaSans | Fixed; confirm palette later |

## Backend

| Area | Found | Problem / impact | Action | When |
|---|---|---|---|---|
| Structure | `main.py`, `config.py`, `src/routers/health.py`, empty `src/controllers/` | Flat layout; no place for services | `app/` package with api / services / browser / security layers; `main.py` is now only a dev entry point | Fixed |
| Packaging | `uv init --package` build backend with no package (fixed earlier in this session) | `uv add` failed | Plain app project | Fixed |
| Dependencies | fastapi[standard], python-dotenv, uvicorn (duplicated by fastapi[standard]) | Minor duplication | Added only sqlalchemy[asyncio], asyncpg, aiosqlite, alembic; pytest dev. httpx and jinja2 come with fastapi[standard] | uvicorn duplicate left (harmless) |
| Config | `PORT` via dotenv; `.env` **not git-ignored** | Secrets (LLM key, DB URL) would be committed | `.env`, `storage/`, `testpilot.db` ignored; `.env.example` added | Fixed |
| Schemas / DB / async / logging / errors | None | — | Pydantic contracts, async SQLAlchemy, Alembic, structured job errors, logging config | Fixed |
| Dev server host | `0.0.0.0` | Exposed the dev API to the LAN | `127.0.0.1` | Fixed |
| Security | None | — | SSRF guard, DNS pinning, action allowlist, prompt fencing, authorization checkbox | Fixed (auth deferred) |

## Browser automation

Nothing existed (no Playwright either). Built on agent-browser 0.45.0 with system Chrome; see [BROWSER_ENGINE.md](BROWSER_ENGINE.md). Playwright was not added: agent-browser covers every capability needed, and one fewer browser download matters on this machine.

## Infrastructure

| Area | Found | Action | When |
|---|---|---|---|
| Docker / Redis / Postgres / workers | None. Docker daemon was stopped, Redis not installed, local Postgres not running, ~2.7 GB disk free | Supabase via `DATABASE_URL` (SQLite fallback), in-process jobs instead of Celery+Redis (see ARCHITECTURE.md) | Deliberate; revisit for scale |
| File storage | None | Local `STORAGE_DIR` served at `/evidence` | Object storage later |
| Deployment | None | Documented in PRD §19 | Later |
| Git | `backend/` and `frontend/` had their own `.git` (from `uv init` / `create-next-app`) | Removed earlier in this session | Fixed |

## Code quality (after implementation)

| Check | Result |
|---|---|
| Lint | `ruff check` clean (backend), `eslint` clean (frontend) |
| Types | `tsc --noEmit` clean; Python fully annotated in `app/` |
| Tests | 31 passing (27 unit, 4 end-to-end with a real browser) |
| Large files | Largest modules: `schemas.py` (345 lines), `planner/rules.py` (261), `models.py` (258), `browser/adapters/agent_browser.py` (246); `app/` is about 3.3k lines in total |
| Circular imports | None (a bugs ↔ executions FK cycle was removed during design) |
| Known shortcuts | Marked with `ponytail:` comments: in-process jobs, local storage, JSON columns, SSE polling, unpinned subresources, unverified engines |

## Bugs found and fixed during implementation

1. `GET /api/projects` crashed with `MissingGreenlet`: `ProjectSummary` fields share names with ORM relationships, which triggered async lazy loads. Fixed and covered by e2e.
2. Explorations hung under uvicorn (uvloop): the agent-browser daemon inherited the stdout pipe. Output now goes to temp files; tests run on uvloop.
3. A launch that timed out left a daemon running, because `close()` skipped sessions that never finished launching. Fixed; e2e asserts no leaked sessions.
4. One 404 was reported as two bugs (health test vs link test): the fingerprint included the category. Fingerprints now key on the issue signature.
5. `/` and `/index.html` were inventoried twice, which pushed real pages past the responsive-test cap. Duplicate-content detection added.
6. A `novalidate` form that reloaded on submit could pass `assert_field_invalid`, because the fresh empty field was invalid. Retained-value and query-string checks added.
