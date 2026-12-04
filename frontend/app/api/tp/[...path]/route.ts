import { createHmac } from "node:crypto";
import { authReady, getAuth } from "@/lib/auth";

/**
 * The only way the browser reaches the TestPilot API.
 * 1. Validate the Better Auth session against the database (never the cookie cache, so sign-out and revocation apply at once).
 * 2. Forward to FastAPI with `x-testpilot-auth: <ts>.<user id>.<hmac>`; FastAPI trusts nothing else.
 * Streams are passed through untouched, so live progress (SSE) works.
 */
const BACKEND = (process.env.BACKEND_URL ?? "http://127.0.0.1:8080").replace(/\/$/, "");
const ALLOWED_ROOTS = new Set(["api", "evidence"]);
// Validators pass through both ways so the browser can revalidate screenshots with a 304 instead of re-downloading.
const FORWARD = ["content-type", "accept", "if-none-match", "if-modified-since"];
const PASS_THROUGH = ["content-type", "retry-after", "content-disposition", "cache-control", "x-accel-buffering", "etag", "last-modified", "vary", "x-page-url"];

/** A hung API must not hold requests forever. Live progress streams stay open; PDFs, workbooks and the login browser are slow,
 * and test generation waits on the AI model (LLM_TIMEOUT, tried twice) and writes hundreds of rows. */
function timeoutFor(path: string[]) {
  const last = path[path.length - 1];
  const slow = last === "report.pdf" || last === "report.xlsx" || path.includes("login");
  // ponytail: one long request; make generation a background job like exploration if sites outgrow this.
  return last === "events" ? undefined : last === "generate" ? 300_000 : slow ? 120_000 : 30_000;
}

function signedHeader(userId: string, secret: string) {
  const ts = String(Math.floor(Date.now() / 1000));
  const uid = Buffer.from(userId).toString("base64url");
  const mac = createHmac("sha256", secret).update(`${ts}.${uid}`).digest("hex");
  return `${ts}.${uid}.${mac}`;
}

const problem = (status: number, detail: string) => Response.json({ detail }, { status });

async function forward(request: Request, ctx: RouteContext<"/api/tp/[...path]">) {
  // CI: an API token (`Authorization: Bearer tp_...`) is passed to FastAPI untouched, and FastAPI authenticates it
  // (hash check, scopes, expiry, rate limit). It is never combined with a signed user header.
  const bearer = request.headers.get("authorization");
  const viaToken = bearer?.startsWith("Bearer tp_") ?? false;

  let session = null;
  if (!viaToken) {
    await authReady();
    session = await getAuth().api.getSession({ headers: request.headers, query: { disableCookieCache: true } });
    if (!session) return problem(401, "Not signed in");
  }

  const secret = process.env.INTERNAL_AUTH_SECRET;
  if (!viaToken && !secret) return problem(500, "INTERNAL_AUTH_SECRET is not set in frontend/.env.local");

  const { path } = await ctx.params;
  if (!ALLOWED_ROOTS.has(path[0]) || path.some((s) => s === ".." || s === "." || s.includes("/") || s.includes("\\"))) {
    return problem(404, "Not found");
  }

  const headers = new Headers();
  if (viaToken && bearer) {
    headers.set("authorization", bearer);
    const fwd = request.headers.get("x-forwarded-for"); // so failed-login throttling counts the real client (backend: TRUST_FORWARDED_FOR)
    if (fwd) headers.set("x-forwarded-for", fwd);
  } else if (session && secret) {
    headers.set("x-testpilot-auth", signedHeader(session.user.id, secret));
  }
  for (const h of FORWARD) {
    const v = request.headers.get(h);
    if (v) headers.set(h, v);
  }
  const hasBody = request.method !== "GET" && request.method !== "HEAD";

  const timeout = timeoutFor(path);
  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND}/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      signal: timeout ? AbortSignal.any([request.signal, AbortSignal.timeout(timeout)]) : request.signal,
      redirect: "manual",
      cache: "no-store",
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "TimeoutError") return problem(504, "The TestPilot API took too long to answer.");
    return problem(502, "The TestPilot API is not reachable. Is the backend running?");
  }

  const out = new Headers();
  for (const h of PASS_THROUGH) {
    const v = upstream.headers.get(h);
    if (v) out.set(h, v);
  }
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export { forward as GET, forward as POST, forward as PATCH, forward as PUT, forward as DELETE };
