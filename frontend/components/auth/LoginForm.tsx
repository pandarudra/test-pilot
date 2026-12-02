"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Horizon } from "@/components/landing/Visuals";
import { LogoMark } from "@/components/Logo";
import { authClient } from "@/lib/auth-client";
import { safeNext } from "@/lib/safe-next";

const RESEND_SECONDS = 30;
const field =
  "min-h-12 w-full rounded-[10px] border border-hairline bg-panel px-4 text-[16px] outline-none transition-[border-color,box-shadow] duration-150 placeholder:text-ink-soft hover:border-ink-soft focus:border-ink focus:ring-1 focus:ring-ink";
const primary =
  "inline-flex min-h-12 w-full items-center justify-center rounded-full bg-ink px-6 text-[15px] font-[500] text-canvas transition-[opacity,transform] duration-150 hover:opacity-85 active:scale-[0.98] disabled:pointer-events-none disabled:opacity-45";
const quiet = "text-[14px] font-[500] underline decoration-hairline underline-offset-4 transition-colors hover:decoration-ink disabled:pointer-events-none disabled:no-underline disabled:text-ink-soft";

function explain(error: { code?: string; message?: string; status?: number } | null | undefined) {
  if (!error) return null;
  if (error.status === 429) return "Too many tries. Wait a minute and try again.";
  switch (error.code) {
    case "INVALID_OTP":
      return "That code is not right. Check it and try again.";
    case "OTP_EXPIRED":
      return "That code has expired. Ask for a new one.";
    case "TOO_MANY_ATTEMPTS":
      return "Too many wrong codes. Ask for a new one.";
    case "INVALID_EMAIL":
      return "That email address does not look right.";
  }
  return error.message || "Something went wrong. Try again.";
}

export function LoginForm() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const session = authClient.useSession();
  const [step, setStep] = useState<"email" | "code">("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cooldown, setCooldown] = useState(0);
  const codeRef = useRef<HTMLInputElement>(null);

  // Already signed in (for example in another tab): go straight on.
  useEffect(() => {
    if (session.data) router.replace(next);
  }, [session.data, next, router]);

  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);

  useEffect(() => {
    if (step === "code") codeRef.current?.focus();
  }, [step]);

  async function sendCode(e?: React.FormEvent) {
    e?.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    const { error } = await authClient.emailOtp.sendVerificationOtp({ email: email.trim().toLowerCase(), type: "sign-in" });
    setBusy(false);
    if (error) return setError(explain(error));
    setCode("");
    setCooldown(RESEND_SECONDS);
    setStep("code");
  }

  async function verify(value: string) {
    if (busy || value.length !== 6) return;
    setBusy(true);
    setError(null);
    const { error } = await authClient.signIn.emailOtp({ email: email.trim().toLowerCase(), otp: value });
    if (error) {
      setBusy(false);
      setCode("");
      setError(explain(error));
      codeRef.current?.focus();
      return;
    }
    router.replace(next);
    router.refresh();
  }

  function onCode(raw: string) {
    const digits = raw.replace(/\D/g, "").slice(0, 6);
    setCode(digits);
    setError(null);
    if (digits.length === 6) void verify(digits); // pasted or autofilled codes sign in at once
  }

  return (
    <main className="min-h-svh lg:grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <section className="flex min-h-svh flex-col px-6 py-8 sm:px-12 lg:min-h-0 lg:py-10">
        <Link href="/" className="flex w-fit items-center gap-2.5 text-[17px] font-[600] tracking-[-0.3px]">
          <LogoMark />
          TestPilot
        </Link>

        <div className="mx-auto flex w-full max-w-[380px] flex-1 flex-col justify-center py-14">
          <h1 className="rise text-[clamp(30px,3.4vw,40px)] leading-[1.06] font-[300] tracking-[-0.04em]">
            {step === "email" ? "Get started with TestPilot" : "Check your email"}
          </h1>
          <p className="rise mt-4 text-[15px] leading-[1.6] text-ink-soft [animation-delay:80ms]">
            {step === "email" ? (
              "Enter your email and we will send you a six-digit code. That is all it takes, whether you are new or coming back."
            ) : (
              <>
                We sent a six-digit code to <span className="font-[500] text-ink">{email.trim().toLowerCase()}</span>. It works for ten minutes.
              </>
            )}
          </p>

          {step === "email" ? (
            <form onSubmit={sendCode} className="rise mt-9 space-y-4 [animation-delay:160ms]" noValidate>
              <label className="block">
                <span className="mb-2 block text-[14px] font-[500]">Email</span>
                <input
                  type="email"
                  required
                  autoFocus
                  autoComplete="email"
                  inputMode="email"
                  placeholder="you@company.com"
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    setError(null);
                  }}
                  aria-invalid={!!error}
                  aria-describedby={error ? "login-error" : undefined}
                  className={field}
                />
              </label>
              {error && (
                <p id="login-error" role="alert" className="text-[14px] text-[#d4553f]">
                  {error}
                </p>
              )}
              <button type="submit" disabled={busy || !email.includes("@")} className={primary}>
                {busy ? "Sending…" : "Email me a code"}
              </button>
            </form>
          ) : (
            <div className="mt-9 space-y-4">
              <label className="block">
                <span className="mb-2 block text-[14px] font-[500]">Six-digit code</span>
                <input
                  ref={codeRef}
                  value={code}
                  onChange={(e) => onCode(e.target.value)}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]*"
                  maxLength={6}
                  placeholder="000000"
                  disabled={busy}
                  aria-invalid={!!error}
                  aria-describedby={error ? "login-error" : undefined}
                  className={`${field} text-center font-mono text-[26px] tracking-[0.5em] indent-[0.5em]`}
                />
              </label>
              {error && (
                <p id="login-error" role="alert" className="text-[14px] text-[#d4553f]">
                  {error}
                </p>
              )}
              <button type="button" onClick={() => verify(code)} disabled={busy || code.length !== 6} className={primary}>
                {busy ? "Checking…" : "Continue"}
              </button>
              <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                <button type="button" onClick={() => sendCode()} disabled={busy || cooldown > 0} className={quiet}>
                  {cooldown > 0 ? `Send a new code in ${cooldown}s` : "Send a new code"}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setStep("email");
                    setError(null);
                    setCode("");
                  }}
                  className={quiet}
                >
                  Use a different email
                </button>
              </div>
            </div>
          )}
        </div>

        <p className="text-[13px] text-ink-soft">Only test sites you own or have permission to test.</p>
      </section>

      <aside aria-hidden className="relative hidden overflow-hidden rounded-[var(--radius-xl)] bg-terminal text-white lg:m-3 lg:block">
        <Horizon seed={11} glow={0.75} className="absolute inset-0" />
        <div className="absolute inset-0 bg-gradient-to-b from-[#080c1a]/65 via-[#080c1a]/15 to-transparent" />
        <p className="absolute inset-x-12 top-1/3 max-w-[16ch] text-[clamp(32px,3.6vw,52px)] leading-[1.05] font-[300] tracking-[-0.045em] text-balance [text-shadow:0_2px_36px_rgba(8,12,26,0.6)]">
          A pass means the browser checked it.
        </p>
      </aside>
    </main>
  );
}
