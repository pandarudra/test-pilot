# API tokens

Milestone 2, 2026-12-03. Lets automation (CI, scripts) call the TestPilot API without a person signing in. Threat model: T5 in [SECURITY_THREAT_MODEL.md](SECURITY_THREAT_MODEL.md).

## Quick start

1. Sign in, open **Settings → API tokens**.
2. Name it (what will use it), pick **one project** where you can, choose the **CI runner** preset (`runs:read`, `runs:write`, `reports:read`) and an expiry.
3. Copy the token from the green panel. **It is shown once.** TestPilot keeps only a hash.
4. Store it in your CI system's secret store. Use it as `Authorization: Bearer <token>`.

```bash
curl -H "Authorization: Bearer $TESTPILOT_TOKEN" "$TESTPILOT_URL/api/projects/<project-id>/runs"
```

For the Next.js deployment, API calls go through the gateway: `https://your-host/api/tp/api/...` (it forwards the `Authorization` header and client IP). If you expose the FastAPI service directly, use its URL. `ci/testpilot.py --url` takes either.

## Token format

`tp_<12 hex key id>_<43 url-safe characters>` (256 bits of randomness from `secrets.token_urlsafe`). The key id is a public lookup handle (it is also shown in the UI as the "prefix"); the rest is the secret.

## What is stored

| Stored | Not stored |
|---|---|
| SHA-256 of the whole token, key id, name, scopes, project, owner, created / expires / last-used / revoked times | The token itself |

A database leak therefore does not give anyone a working token. A plain SHA-256 is appropriate (not a slow password hash) because the secret is 256 random bits, so there is nothing to brute-force.

The token is never logged: the audit logger redacts any field called `token`, `secret`, `authorization`, `password`, `cookie` or `api_key`, and request logging does not record headers. Tests grep the logs for the secret.

## Scopes

There is **no admin scope** and no default scope. A token must name what it can do.

| Scope | Allows |
|---|---|
| `projects:read` | list/see projects, pages found by exploration, the dashboard |
| `projects:write` | create projects, start/cancel explorations |
| `tests:read` | see test cases |
| `tests:write` | generate and edit test cases |
| `runs:read` | see runs, results, run events, evidence (screenshots) |
| `runs:write` | start and cancel runs |
| `bugs:read` | see bugs and questions |
| `bugs:write` | change bug status, answer questions, request AI analysis |
| `reports:read` | download HTML, PDF, JUnit XML and JSON reports |

Every API route is listed in `backend/app/scopes.py` with the scope it needs. A route that is **not** listed is refused for tokens (fail closed), so adding an endpoint without deciding its scope cannot accidentally expose it. The check runs on every request, on the matched route template (not on the raw path).

A token **can never**: manage tokens, delete a project, read server settings (`GET /api/settings`). Those are session-only.

A scope failure is `403` with the scope that was needed: `This API token cannot do that: it needs runs:write`.

## Project and organisation scope

- **All my projects** (project = none): the token acts as its owner and can see every project the owner owns. The model today is one owner per project; there is no separate organisation entity yet, so "org-scoped" means "all of the owner's projects". Real multi-member organisations arrive with M8 (teams); the token table already carries `owner_id`, so tokens will follow.
- **One project**: the token can see and touch only that project. Other projects answer `404`, exactly as if they did not exist. It also cannot create projects (even with `projects:write`) and `GET /api/projects` lists only its project.
- Deleting a project deletes tokens bound to it.

## Lifecycle

| Action | Endpoint (session only) | Notes |
|---|---|---|
| List | `GET /api/tokens` | metadata only: name, prefix, scopes, project, created, expires, last used, status |
| Show one | `GET /api/tokens/{id}` | same metadata |
| Create | `POST /api/tokens` | body `{name, scopes[], project_id?, expires_in_days?}`; default expiry 90 days, max 365, `null` = never (discouraged); returns the secret once; max 50 active tokens per user |
| Revoke | `DELETE /api/tokens/{id}` | effective on the next request (checked in the database every time; there is no cache to expire) |
| Rotate | `POST /api/tokens/{id}/rotate` | body `{grace_hours: 0–72}`; creates a replacement with the same name, scopes and project and returns it once; the old token is revoked now, or at `now + grace_hours` so you can swap the CI secret without downtime |
| Scope list | `GET /api/tokens/scopes` | for the UI |

Status is `active`, `expired` or `revoked`. Expired and revoked tokens stay listed (greyed) so you can see what existed; they never authenticate again.

`last_used_at` is written at most once a minute per token (so a busy pipeline does not write on every request); treat it as "recently", not as a precise clock.

## Brute-force and abuse limits

| Limit | Default | Setting |
|---|---|---|
| Failed token attempts per client address | 10 per 5 minutes, then `429` with `Retry-After: 300` | `TOKEN_FAILURE_LIMIT` |
| Requests per token | 600 per minute, then `429` with `Retry-After: 60` | `TOKEN_REQUESTS_PER_MINUTE` |

Comparison is constant-time (`hmac.compare_digest` on hashes). An unknown key id still performs a dummy comparison, so response time does not reveal whether a key id exists. A wrong token answers the same generic `401 Invalid or expired API token` whether the key id is unknown or the secret is wrong; only a caller who proves they hold the right secret is told it is `revoked` or `expired`.

The client address is the socket peer. Behind a reverse proxy it would be the proxy for everyone, which would let one attacker lock out everyone (or let attackers hide), so set `TRUST_FORWARDED_FOR=true` **only** when a proxy you control sets `X-Forwarded-For`. The Next.js gateway passes on the `X-Forwarded-For` it received, for this purpose.

Limits are in process memory. They are correct for one API instance; with several instances each has its own counters (documented in TECHNICAL_ROADMAP for M10 when a shared store arrives).

## Audit events

JSON lines on the `testpilot.audit` logger. Fields never include the secret.

`token.created`, `token.used`, `token.rotated`, `token.revoked`, `token.auth_failed` (reason: `malformed`, `unknown_or_wrong`, `revoked`, `expired`), `token.auth_throttled`, `token.rate_limited`, `token.scope_denied`, `report.exported`. Events carry the key id (public) and the owner, plus client address where relevant. A persistent audit table is deferred to M10; today these go to the log stream.

## Database

Table `api_tokens` (migration `d5f7b9c1e3a4`, after `c4e6a8b0d2f3`): unique `public_id` and `key_id`, a `rotated_from_id` link to the token it replaced, `token_hash`, `owner_id` (indexed), `project_id` (foreign key to `projects`, `ON DELETE CASCADE`, indexed), `scopes` JSON, timestamps. To apply:

```bash
cd backend
uv run alembic upgrade head      # or: make migrate
uv run alembic downgrade -1      # rollback: drops api_tokens only
```

The migration only creates a table; it does not alter existing data, so it is safe to run while the previous code is still serving (the old code ignores the table).

## Operating advice

- One token per consumer (per repository or pipeline), limited to one project, shortest expiry you can tolerate.
- Rotate with a grace period, update the CI secret, then let the old token lapse.
- If a token leaks: **Revoke** it. It stops working immediately. Then check `token.used` / `report.exported` events for its key id.
- Do not paste tokens into issues, logs or command lines. The CI script accepts the token only from an environment variable and refuses `--token`.
