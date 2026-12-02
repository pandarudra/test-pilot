import { getSessionCookie } from "better-auth/cookies";
import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { authReady, getAuth } from "@/lib/auth";
import { safeNext } from "@/lib/safe-next";

/**
 * Route protection that runs before any page is sent, so a signed-out or expired visitor never sees
 * the app shell, not even for a moment.
 *
 * Fast on purpose: no cookie means no work at all; with a cookie, Better Auth's signed cookie cache
 * answers from the cookie's signature (no database) for 60 s, then re-checks the database.
 * This is the page gate only. The API gateway (app/api/tp) always checks the database, and FastAPI
 * verifies its own signed header, so a revoked session can still never read data.
 */
async function signedIn(request: NextRequest) {
  if (!getSessionCookie(request)) return false;
  try {
    await authReady();
    return Boolean(await getAuth().api.getSession({ headers: request.headers }));
  } catch {
    return false; // can't tell: fail closed
  }
}

export async function proxy(request: NextRequest) {
  const { pathname, search, searchParams } = request.nextUrl;
  const ok = await signedIn(request);

  if (pathname === "/login") {
    // Already signed in: skip the form instead of flashing it.
    return ok ? NextResponse.redirect(new URL(safeNext(searchParams.get("next")), request.url)) : NextResponse.next();
  }
  if (ok) return NextResponse.next();

  const login = new URL("/login", request.url);
  login.searchParams.set("next", pathname + search);
  const response = NextResponse.redirect(login);
  // A stale cookie would otherwise keep being sent; drop it so the next visit takes the cookie-free fast path.
  for (const cookie of request.cookies.getAll()) {
    if (cookie.name.includes("better-auth")) response.cookies.delete(cookie.name);
  }
  return response;
}

export const config = {
  matcher: ["/login", "/dashboard/:path*", "/projects/:path*", "/runs/:path*", "/bugs/:path*", "/reports/:path*", "/settings/:path*"],
};
