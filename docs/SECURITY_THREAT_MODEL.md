# Security threat model

2026-12-03. Reference frameworks: OWASP ASVS (V1 architecture, V4 access control, V5 validation, V8 data protection, V12 files, V13 API) and OWASP Top 10. These guide the design; nothing here claims ASVS compliance. Findings F# refer to [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md).

## 1. Assets
Users' source of truth (projects, test steps, findings, evidence screenshots); credentials the product will hold for target sites (M3); the TestPilot host and its network position (a browser that visits attacker-chosen URLs); LLM API key; database credentials; the shared `INTERNAL_AUTH_SECRET`.

## 2. Actors
Authenticated customer (may be malicious towards other tenants) · the **site under test** (hostile by assumption: it is arbitrary third-party content rendered in our browser and fed to our LLM) · anonymous internet · a compromised dependency or LLM provider.

## 3. Trust boundaries
Internet → Next.js (session) → signed header → FastAPI → DB / filesystem / browser subprocess → target site. The LLM endpoint is an external service that receives scraped page data.

## 4. Threats and status

| # | Threat | Mitigation today | Gap | Planned |
|---|---|---|---|---|
| T1 | **SSRF via target URL**: user submits `127.0.0.1`, internal DNS names, metadata IP | `check_url` delegates to `netpolicy`: resolves, judges every answer by address (v4/v6, mapped, NAT64), always blocks link-local/metadata/shared/reserved even in private mode; checked at project creation and at the start of every exploration and run. **M2:** the same policy runs again on every connection (T2) | none known for the entry URL | — |
| T2 | **SSRF via the page under test**: redirect, `fetch`, `<img>`, WebSocket to internal hosts | **M2: per-session filtering proxy** (all http/https/ws traffic; checked and connected by IP; redirects re-judged per hop; plaintext WebSocket refused by default; byte/connection/time limits); Chrome flags remove every other way out (no direct resolver, QUIC, WebRTC, DoH, proxy bypass for loopback); fails closed if the proxy dies; proxy and flags survive browser restarts. Real-browser test with a hostile page: zero connections reached the forbidden listener | **Closes F3 for the Chrome process.** Not covered: a browser exploit that escapes the renderer and opens sockets itself (needs T2b) | — |
| T2b | **Browser escape / egress bypass at OS level** | **2026-12-04:** per-session Linux namespaces: no network but a unix socket to the proxy, read-only minimal root, no writable host path, no capabilities, cgroup and rlimit caps, clean environment, fail closed (`test_sandbox.py`) | verified on the development machine only; shared kernel; caps need `systemd --user`; not available in most containers without configuration. `BROWSER_SANDBOX=required` on shared hosts | verify on the real deployment before untrusted tenants |
| T3 | DNS rebinding of the target | **M2:** the proxy resolves once, checks all answers (one bad answer poisons the name) and connects to the checked IP literal; Chrome itself resolves nothing. Tested: answer changes between lookups, mixed public/private answers | none known | — |
| T4 | **Cross-tenant data access** (IDOR) | `owned()`/`owned_project()` return 404 for foreign ids; UUID public ids; evidence route re-checks ownership | Row-level checks are by convention (helper), not enforced in the DB | `test_auth.py` extended per new table in each milestone; M10 evaluates Postgres RLS |
| T5 | Forged identity to the API / stolen automation credential | HMAC-SHA-256 signed header (60 s, constant-time) for the web gateway. **M2 API tokens**: 256-bit random, only the SHA-256 stored, shown once, constant-time compare with dummy compare for unknown keys, scopes checked on every route (fail closed; unlisted routes refused), optional project binding (foreign project = 404), expiry, instant revocation, rotation with grace, failed-attempt throttle (10/5 min/IP), per-token rate limit, never loggable (redaction + test), tokens cannot manage tokens, delete projects or read settings | Header is bearer-style within 60 s; API reachable from network trusts any holder of the gateway secret. Rate-limit counters are per process. Failed-login throttle keys on the client address (needs `TRUST_FORWARDED_FOR` behind a proxy) | keep the API on a private interface; shared limiter store (M10) |
| T6 | **Prompt injection from scraped pages** | Page data fenced in `<untrusted_website_data>`; closing tag stripped; AI output restricted to the `TestStep` allowlist, re-validated against the live page; AI cannot declare defects (anomalies → questions) | LLM can still waste budget or mislead a *question* | M6 token budget; keep verdict deterministic |
| T7 | **Malicious or runaway automation**: arbitrary selectors/scripts/URLs from AI | Allowlisted actions; `extra="forbid"`; selectors must exist on the current page; navigation same-site only; destructive words refused | `evaluate` is internal-only (not reachable from AI steps) | M6 keeps the allowlist when adding actions |
| T8 | **Destructive actions** on the target | Crawler skips destructive links; probes skip destructive buttons; form submission off by default; "authorised to test" confirmation required | Rule-based, word list | M6 human-approval queue; per-environment "safe to mutate" flag |
| T9 | Malicious downloads, browser exploits, sandbox escape | Headless system Chrome per run, process isolated per session, closed on exit, idle-timeout | Chrome runs as the API's user; shared profile directory defaults of agent-browser; no seccomp/container | M10 per-run profile dir, drop privileges / container where available |
| T10 | **Secrets exposure** | No secrets stored yet | F6: step values are plaintext; sample password in rules | M3: AES-GCM vault, `{{secret:…}}`, redaction canary test **before** credentials are accepted |
| T11 | Resource exhaustion (crawl bombs, huge pages, many runs) | Page/depth caps, job timeout 900 s, global concurrency 2, one active run per project, step timeouts; **M2:** per-session proxy limits (64 connections, idle/lifetime timeouts, 200 MB per connection, 1 GB per session), token request limit | No per-tenant quotas | M8 quotas |
| T12 | Report/XSS: scraped text rendered in HTML report or UI | Jinja `autoescape`; React escapes | Not covered by a test | add a canary page with `<script>`/`onerror` in title and text to the benchmark; assert report and UI render it inert (M2) |
| T13 | Evidence path traversal | `resolve()` + `is_relative_to(root)`; ownership by path segment | OK | covered by `test_evidence_files_are_served_only_to_the_owner` |
| T14 | CSRF | API has no cookie auth (header from the gateway); Next/better-auth handles its own cookies | Verify better-auth CSRF settings in deployment | deployment checklist |
| T15 | CORS | Explicit origin list from `CORS_ORIGINS` | `allow_methods/headers="*"` is broader than needed | tighten in M2 |
| T16 | Webhook spoofing (future) | n/a | — | HMAC-SHA-256 signature + timestamp + replay window (M8) |
| T17 | Audit and repudiation | **M2:** structured JSON audit events (`testpilot.audit`) for egress denials/failures, token create/use/revoke/rotate/auth-failure/scope-denial, report exports; denials distinguishable from network failures; secrets and query strings redacted | Events go to the log stream; no persistent, tamper-evident table | M10 audit table |
| T18 | Data sent to the LLM provider | Scraped page summaries, never credentials | Page text may itself be sensitive | per-project switch "do not send page text to an LLM"; document in the UI |

## 5. Security release gates
No open **High** item above for a multi-tenant release. **T2/T3 (F3) are closed for the browser process** (M2) and **T2b is implemented but only verified on the development machine**. It stays a release blocker until `test_sandbox.py` passes on the real worker hosts with `BROWSER_SANDBOX=required`. **T10** blocks once credentials exist. Do not onboard untrusted tenants or claim multi-tenant readiness before both are closed. Every new table needs an ownership test; every new output path (logs, reports, prompts, API) needs the canary-secret grep test.

## 6. Verification procedures
- Hostile local site (**done in M2**, `tests/test_egress_browser.py`): redirects, subresource fetches, workers, WebSocket, rebinding and IP-literal tricks toward `127.0.0.1` and metadata names; assertion: zero connections reach a listener bound there. Unit and proxy tests (`tests/test_egress.py`) cover the policy, encodings, mocked DNS, rebinding, limits and smuggling attempts. Never run against a real metadata service.
- Cross-tenant matrix test: for each endpoint and id type, user B receives 404.
- Canary secret across logs, step results, reports, trace/HAR files, API JSON and LLM request bodies.
- XSS canary page rendered by report and UI.
- Dependency audit (`pip-audit`, `npm audit`) in CI: policy in [CI_INTEGRATION.md](CI_INTEGRATION.md).
- Sandbox boundary (**done on the development machine**, `tests/test_sandbox.py`): real Chrome with its proxy flags removed cannot reach host, LAN, metadata or public addresses; no host files, processes or environment are visible; nothing inside can change the shared socket directory; caps are set on the cgroup.
- Token matrix (**done**, `tests/test_tokens.py`): isolation between users and projects, revocation, expiry, rotation, scope on every route, no secret in logs, brute-force throttle.

## Saved logins (added 2026-12-04)
A saved login is a live session of someone's account. Controls: signed-in people only (no API token), owner-only, encrypted at rest, never served, scrubbed from recorded text, kept from the AI model, state-changing controls off by default. Residual risks: the key is derived from `INTERNAL_AUTH_SECRET` on the same host; screenshots show signed-in data; a link followed behind the login can still change state on a badly built site (GET with side effects); no access log or rotation until the vault (phase B).
