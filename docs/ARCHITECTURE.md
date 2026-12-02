# Architecture

Modular monolith. One FastAPI process owns the API, the background jobs and the browser sessions. One Next.js app is the UI.

```
┌──────────────┐  REST + SSE   ┌──────────────────────── FastAPI (backend/app) ────────────────────────┐
│  Next.js UI  │ ────────────► │ api/        routes (thin)                                              │
│  (frontend)  │ ◄──────────── │ jobs.py     in-process job runner: status/progress/log on the job row  │
└──────────────┘  /evidence/*  │ explorer/   bounded crawler + in-page extract.js                       │
                               │ planner/    rules.py · ai.py (validated) · service.py                  │
                               │ executor/   runner.py · assertions.py                                  │
                               │ bugs/       detector.py (classify, fingerprint, upsert)                │
                               │ ai/         llm.py (OpenAI-compatible) · analysis.py                   │
                               │ reports/    Jinja2 HTML · PDF via the browser                          │
                               │ browser/    base.py (interface, capabilities) · adapters/agent_browser │
                               │ security/   url_guard.py (SSRF, DNS pin, normalization)                │
                               │ models.py · schemas.py · db.py · config.py · storage.py                │
                               └───────┬──────────────────────┬───────────────────────┬────────────────┘
                                       │ subprocess (argv)    │ HTTPS                 │ SQLAlchemy async
                               ┌───────▼────────┐     ┌───────▼────────┐      ┌───────▼─────────────┐
                               │ agent-browser  │     │ LLM endpoint   │      │ Postgres (Supabase) │
                               │ daemon/session │     │ Gemini, NVIDIA │      │ or SQLite fallback  │
                               │  → Chrome CDP  │     │ …(optional)    │      └─────────────────────┘
                               └────────────────┘     └────────────────┘
```

## Authentication

Email one-time codes with [Better Auth](https://better-auth.com) running inside the Next.js app. FastAPI never sees a cookie or a password.

```
browser ──cookie──► Next.js ──► /api/auth/*   Better Auth: send code, verify code, sessions
   │                   └─────► /api/tp/*      gateway: validate session, then call FastAPI with
   │                                          x-testpilot-auth: <ts>.<base64url(user id)>.<hmac-sha256>
   └── proxy.ts validates the session before any page is sent, so signed-out visitors never see the shell
                                              FastAPI: verifies the HMAC (shared INTERNAL_AUTH_SECRET, 60 s window),
                                              scopes every query to that user
```

- **Sign-in:** `/login` asks for an email, Better Auth emails a six-digit code (hashed in the database, valid 10 minutes, 5 attempts, 3 sends per minute), and the same code creates the account for new users. Sessions last 14 days and live in an httpOnly cookie.
- **Three layers of protection:** `proxy.ts` (the page gate, below), the gateway (`app/api/tp/[...path]/route.ts`, validates the session and only forwards `/api/*` and `/evidence/*`), and FastAPI (every router depends on `current_user`; only `/health` is public). Calling the API directly, with no header, a forged header or an expired one, returns 401.
- **Data isolation:** `projects.owner_id` is the Better Auth user id. Every handler loads objects through `owned()`, which resolves the object's project and returns 404 (never 403) for anyone but the owner. List queries and the dashboard filter on the caller's project ids. Evidence files (`/evidence/...`) are served by an authenticated route that maps the path to a run or exploration and checks the owner.
- **The page gate is fast and runs before rendering.** No cookie: redirect at once, no other work (~2 ms). A cookie: Better Auth's signed cookie cache (60 s) is verified by signature with no database read (~5 ms), then re-checked against the database each minute. An expired, forged or stale cookie is redirected to `/login?next=...` and the cookie is cleared; a signed-in visitor opening `/login` is sent straight on (to a safe `next`). So there is no flash of the app for signed-out visitors.
- **Revocation:** the gateway always checks the database (it ignores the cookie cache), so a signed-out or revoked session can never read data, immediately. The page gate may serve an empty app shell for up to 60 s to a revoked cookie replayed elsewhere; every data request in it returns 401 and the client goes to `/login`. Set `cookieCache.enabled` to `false` in `lib/auth.ts` to close that window at the cost of one database read per page navigation.
- **Project ids in URLs are random UUIDs** (`projects.public_id`); the integer primary key stays internal and is never serialized. Job and bug rows report the project's UUID as `project_id` through a `project_uid` property on their models (the `project` relationship is joined-loaded, so no lazy loads happen while serializing).
- **Projects from before sign-in** have no owner. The first person to sign in and open the app claims them (`claim_orphans`); after any project has an owner this does nothing.
- **Where users live:** `AUTH_DATABASE_URL` (Postgres, e.g. Supabase) or, when empty, a SQLite file `frontend/auth.db`. Better Auth creates its own tables on first use (`authReady()`); nothing to run by hand. The auth instance is created lazily, never at import time.
- **Email:** [Resend](https://resend.com), called with a plain `fetch` (`lib/mail.ts`, no SDK). Set `RESEND_API_KEY` and `MAIL_FROM` in `frontend/.env.local`; until you verify a domain, Resend's `onboarding@resend.dev` sender only delivers to your own Resend account email. While the key is the template placeholder, `next dev` prints each code in the terminal instead; `AUTH_LOG_OTP=true` does the same in any mode, and a production build with no key fails loudly. Better Auth sends codes in the background, so a refusal from Resend (unverified domain, bad key) shows in the server log, not in the browser.
- **Secrets:** `BETTER_AUTH_SECRET`, and `INTERNAL_AUTH_SECRET` (identical in `backend/.env` and `frontend/.env.local`). The API refuses to start without the latter.
- **Sign-out** revokes the session and does a full navigation to `/login`, which also discards all client-side cached data.

ponytail: in-memory rate limits (single server process); switch Better Auth to `storage: "database"` when running several instances.

## Performance

**API**
- **Pagination everywhere:** one `Pager` dependency and `fetch_page` helper (`app/api/deps.py`): a COUNT over the filtered query (selecting a constant, so no column is read just to be counted), then LIMIT/OFFSET. Search and filters run in SQL.
- **Light list queries:** each page stores its element counts (`discovered_pages.counts`) when it is saved, so the pages list and the project summaries never load the large JSON columns (`load_only`, and a grouped COUNT instead of loading a project's pages). A test asserts the list SQL never selects them.
- **Composite indexes** for the queries the screens run: bugs by (project, status, last seen), a run's results by (run, status), a project's pages and test cases.
- **No N+1 and no embedded children:** project summaries are built from four grouped queries per page of projects, and a run's results are fetched a page at a time.
- **gzip** (`GZipMiddleware`, over 1 KB, level 5) for JSON and HTML; **conditional GET + immutable caching** for screenshots (see API.md).

**Gateway** (`app/api/tp`): forwards `If-None-Match` / `If-Modified-Since` and passes `ETag`, `Last-Modified` and `Vary` back, so revalidation reaches the API; 30 s timeout (120 s for PDFs, none for live streams); Next gzips what it serves to the browser (a 25-project page went from 7.9 KB to 1.2 KB on the wire).

**Frontend**
- `usePaged` (`lib/paged.ts`): any filter change returns to page 1, the offset is clamped when rows disappear, and the next page is prefetched so "Next" is instant; `keepPrevious` keeps the old page on screen (dimmed) while the next loads, instead of a skeleton. Search boxes are debounced (250 ms). One `Pagination` control (range, page of N, previous/next) is used by every list.
- Optimistic updates work on paged data: resolving a bug updates the list, totals and counts at once, then refetches the visible bug pages so the next bug fills the freed slot; toggling a test updates the project-wide enabled count in every cached page.
- The overview asks only for what it shows (`?limit=1`, `?limit=4`). Stable cache headers for `/shots/*`, `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`, and no `X-Powered-By`.

## Request and job flow

1. `POST /api/projects/{id}/explorations` inserts an `Exploration` row (`queued`) and calls `jobs.start(...)`.
2. `jobs.start` creates an asyncio task. The task takes a concurrency slot, marks the row `running`, runs the work under `JOB_TIMEOUT_SECONDS`, then sets `completed`/`failed`/`cancelled`.
3. Work functions report through `JobContext.log()` / `update()`, and every call is committed immediately.
4. `GET /api/.../events` (SSE) polls the row once a second and pushes it when it changes. It ends with `event: done`.
5. Cancellation calls `task.cancel()`. The `async with` around the browser session closes Chrome.

Exploration and test runs share this machinery. Only the work function differs (`explorer.crawler.run_exploration`, `executor.runner.run_tests`).

## Layering rules

- Routes in `app/api/` validate input, load rows and call a service. They hold no business logic.
- Only `app/browser/adapters/` talks to agent-browser. Everything else uses the `BrowserSession` interface.
- Only `app/ai/llm.py` talks to an LLM.
- Only failed assertions create bugs (`executor` → `bugs.detector.record_bug`).

## Key decisions

| Decision | Why | Revisit when |
|---|---|---|
| **No Celery/Redis**: jobs are asyncio tasks in the API process, with state in the DB | The dev machine is low on disk and Docker space. The browser work is I/O-bound subprocess calls, which asyncio handles well. One process keeps cancellation trivial. | More than one API worker is needed, or jobs must survive restarts → arq/RQ/Celery + Redis. `jobs.py` is the only file to replace. |
| **SSE, not WebSockets** | Progress is one-way, and SSE is plain HTTP with built-in reconnect. | Interactive remote control of the browser. |
| **agent-browser CLI via subprocess, not MCP** | Each command is a short-lived process with `--json` output. There's no long-lived stdio session to supervise, and per-run isolation is just `--session`. | Throughput needs persistent connections → `agent-browser mcp`. |
| **Selectors from our own extraction script, not snapshot refs** | Refs go stale after navigation. Tests run later in a new session, so they need stable CSS selectors. The snapshot is still stored for accessibility context. | — |
| **JSON columns for page elements, steps and results** | They are always read and written as a whole. | Cross-page element queries are needed. |
| **SQLite fallback** | The app runs before a Supabase URL is added. | Never in production: set `DATABASE_URL`. |
| **Local evidence directory** | Simple. Paths in the DB are relative keys. | Multiple API hosts → Supabase Storage/S3 (`storage.py`). |
| **Report PDF via the same browser** | No extra PDF dependency (WeasyPrint etc. need system libraries and disk). | — |

## Configuration

All configuration is in `backend/.env` (see `backend/.env.example`), read once by `app/config.py`.

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | 8080 | API port |
| `DATABASE_URL` | SQLite file | Supabase/Postgres URI (`postgresql://` is converted to `postgresql+asyncpg://`) |
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` | empty | OpenAI-compatible LLM endpoint; empty disables AI |
| `BROWSER_EXECUTABLE_PATH` | agent-browser's choice | Use system Chrome instead of downloading one |
| `BROWSER_ENGINE`, `EXPLORE_ENGINE`, `EXECUTE_ENGINE`, `VISUAL_ENGINE`, `REPORT_ENGINE` | chrome | Engine preference per purpose (capability-checked) |
| `ALLOW_PRIVATE_TARGETS` | false | Allow localhost/private IPs (local development only) |
| `CRAWL_MAX_PAGES`, `CRAWL_MAX_DEPTH` | 15, 2 | Exploration bounds |
| `MAX_CONCURRENT_JOBS`, `JOB_TIMEOUT_SECONDS` | 2, 900 | Job limits |
| `BROWSER_COMMAND_TIMEOUT` | 45 | Seconds per agent-browser command |
| `STORAGE_DIR` | `backend/storage` | Screenshots and reports |
| `CORS_ORIGINS` | `http://localhost:3000` | Allowed UI origins |

Frontend: `NEXT_PUBLIC_API_URL` (default `http://127.0.0.1:8080`).

## Frontend structure

- Next.js 16 App Router with `cacheComponents` on. Routes are split into the landing page (`app/page.tsx`) and the `(app)` group, which wraps everything else in the sidebar layout. Data is fetched client-side from the API. `lib/api.ts` holds the typed client and types.
- **State: zustand** (`lib/store.ts`).
  - `useQueries` is a cache keyed by API path. `useQuery(path)` shows cached data at once and revalidates on mount, and concurrent requests for the same path are shared. `invalidate(prefix)` refetches matching queries that are on screen and drops the rest.
  - `useJobStream` writes live job updates (SSE) into the cached `/api/runs/:id` or `/api/explorations/:id` entry, then invalidates dependent views when the job finishes.
  - `useUI` holds the mobile nav state and toasts.
- **Optimistic updates** (`lib/actions.ts`):
  - Bug status: patches the bug detail, every bug list (removing the bug from lists filtered to another status), and the open-bug counts on the dashboard, sidebar and project.
  - Test-case enable/disable, single or bulk.
  - Project delete.

  Each action patches the cache before the request and keeps a snapshot of only the entries it touched. On failure it restores them and shows a toast; on success it reconciles with the server response.
- Dynamic routes are thin server pages that render a client view inside `<Suspense>` (`components/Suspended.tsx`). This is required because `useParams` suspends under Cache Components.
- `components/ui.tsx` holds the design-system primitives: pill buttons, panels, state-tinted blocks, 6px status chips, segmented control, table, and the loading, empty and error states.
- **Design direction (two themes of one design):** near-black and off-white canvases, hairline rules, gray secondary text, large rounded panels, mono micro-labels, Manrope (light weights for display) plus JetBrains Mono. Tokens live in `app/globals.css` as CSS variables that flip with the theme: system preference by default, with a light/dark/system toggle stored in `localStorage` (`components/Theme.tsx`; a tiny inline script applies it before first paint). Token names are stable (`ink`, `canvas`, `panel`, `hairline`, …). The old pastel `block-*` names now resolve to state tints (ok, bad, warn, running, accent).
- **App screens follow the landing page's language** (`components/ui.tsx`): `PageHeader` (mono label, light display title, quiet lead), `SectionTitle` with a mono label, `HorizonPanel` (the hero landscape at app scale, used for the dashboard, run and exploration headers), `Stage` (dark panel on teal arcs: new-project steps, AI analysis), `Window` (product frame for screenshots and logs), open rule-based tables and lists, and `Empty` states over faint arcs. The sidebar is an inset rounded panel that collapses to an icon rail (the choice is stored and applied before first paint via `<html data-nav>`), with the account as its lowest element (avatar and email; click for a popover with the full email, the system/light/dark theme picker and sign out, which opens above the row, or beside it on the icon rail); project tabs use the same line-above-label pattern as the landing page's feature list.
- **Landing page** (`app/page.tsx`, `components/landing/`): hero and section bands use a ridgeline landscape drawn as seeded SVG (`Horizon`); product windows sit on teal arcs and show real dark-mode screenshots from `public/shots/` (regenerate them after UI changes); the "what it catches" marquee lists only checks that are implemented; the only code sample is a real test from the fixture site.
- Navigation is a floating left sidebar (`components/Sidebar.tsx`) with the open-bug count. Below 1024px it collapses to a bar with a menu button that opens a full-canvas overlay (closes on Escape and on navigation).
- Routes: `/` landing · `/dashboard` · `/projects` · `/projects/new` · `/projects/[id]` (overview + live explorer) · `/projects/[id]/pages[/pageId]` · `/projects/[id]/tests` · `/projects/[id]/runs` · `/projects/[id]/bugs` · `/runs` · `/runs/[id]` (live execution) · `/bugs` · `/bugs/[id]` · `/reports` · `/settings`.
