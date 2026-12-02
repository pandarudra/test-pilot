import { betterAuth } from "better-auth";
import { getMigrations } from "better-auth/db/migration";
import { emailOTP } from "better-auth/plugins";
import Database from "better-sqlite3";
import path from "node:path";
import { Pool } from "pg";
import { sendOtpEmail } from "@/lib/mail";

const OTP_MINUTES = 10;

function database() {
  const url = process.env.AUTH_DATABASE_URL;
  if (url) {
    // Supabase and most hosted Postgres require TLS; their certificates are not in Node's trust store.
    return new Pool({ connectionString: url, ssl: /supabase|neon|render|amazonaws/.test(url) ? { rejectUnauthorized: false } : undefined });
  }
  const db = new Database(process.env.AUTH_SQLITE_PATH ?? path.join(process.cwd(), "auth.db"));
  db.pragma("journal_mode = WAL");
  return db;
}

function create() {
  return betterAuth({
    appName: "TestPilot",
    database: database(),
    // cookieCache lets the page gate (proxy.ts) validate a session from its signed cookie, with no database read.
    session: { expiresIn: 60 * 60 * 24 * 14, updateAge: 60 * 60 * 24, cookieCache: { enabled: true, maxAge: 60 } },
    // ponytail: in-memory rate limits (one server process). Use storage: "database" behind several instances.
    rateLimit: {
      enabled: true,
      window: 60,
      max: 100,
      customRules: {
        "/email-otp/send-verification-otp": { window: 60, max: 3 },
        "/sign-in/email-otp": { window: 60, max: 10 },
      },
    },
    plugins: [
      emailOTP({
        otpLength: 6,
        expiresIn: OTP_MINUTES * 60,
        allowedAttempts: 5,
        storeOTP: "hashed",
        async sendVerificationOTP({ email, otp, type }) {
          await sendOtpEmail(email, otp, type, OTP_MINUTES);
        },
      }),
    ],
  });
}

// One instance per server process, even across dev hot reloads. Created on first use, never on import:
// importing this module (for example while `next build` collects routes) must not open a database.
const g = globalThis as unknown as { __tpAuth?: ReturnType<typeof create>; __tpAuthReady?: Promise<void> };

export function getAuth() {
  return (g.__tpAuth ??= create());
}

/** Creates Better Auth's tables on first use (users, sessions, one-time codes). Idempotent. */
export function authReady(): Promise<void> {
  g.__tpAuthReady ??= getMigrations(getAuth().options)
    .then((m) => m.runMigrations())
    .catch((e) => {
      g.__tpAuthReady = undefined; // try again on the next request
      throw e;
    });
  return g.__tpAuthReady;
}
