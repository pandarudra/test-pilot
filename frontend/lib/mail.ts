const KIND: Record<string, string> = {
  "sign-in": "continue to TestPilot",
  "email-verification": "verify your email",
  "forget-password": "reset your password",
  "change-email": "confirm your new email",
};

/** A real key looks like `re_...`; empty or the template's placeholder means "not set up yet". */
function resendKey() {
  const key = process.env.RESEND_API_KEY?.trim();
  return key &&
    key.startsWith("re_") &&
    !/placeholder|your_api_key|xxxx/i.test(key)
    ? key
    : null;
}

/**
 * Emails the one-time code with Resend (https://resend.com/docs/api-reference/emails/send-email).
 * No usable key: in `next dev`, or with AUTH_LOG_OTP=true, the code is printed in this terminal;
 * anywhere else sending fails loudly instead of silently dropping codes.
 */
export async function sendOtpEmail(
  to: string,
  otp: string,
  type: string,
  minutes: number,
) {
  if (
    process.env.AUTH_LOG_OTP === "true" ||
    process.env.NODE_ENV !== "production"
  ) {
    console.log(
      `\n  [auth] Sign-in code for ${to}: ${otp}  (valid ${minutes} min; set RESEND_API_KEY to email it)\n`,
    );
    return;
  }
  const key = resendKey();
  if (!key) {
    throw new Error(
      "RESEND_API_KEY is not set, so sign-in codes cannot be emailed.",
    );
  }

  const action = KIND[type] ?? "continue";

  const res = await fetch(
    `${process.env.RESEND_API_URL ?? "https://api.resend.com"}/emails`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${key}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        from: process.env.MAIL_FROM || "TestPilot <onboarding@resend.dev>",
        to: [to],
        subject: `${otp} is your TestPilot code`,
        text: `Your code to ${action} is ${otp}.\n\nIt expires in ${minutes} minutes. If you did not ask for it, you can ignore this email.`,
        html: `<div style="font-family:system-ui,sans-serif;max-width:420px;margin:0 auto;padding:24px;color:#0d0d0d">
        <p style="margin:0 0 16px;font-size:15px">Your code to ${action}:</p>
        <p style="margin:0 0 20px;font-size:34px;letter-spacing:8px;font-weight:300;font-family:ui-monospace,Menlo,monospace">${otp}</p>
        <p style="margin:0;font-size:13px;color:#6b6b69">It expires in ${minutes} minutes. If you did not ask for it, you can ignore this email.</p></div>`,
      }),
      signal: AbortSignal.timeout(10_000),
    },
  );
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as {
      message?: string;
    } | null;
    throw new Error(
      `Resend refused the email (${res.status}): ${body?.message ?? "no details"}`,
    );
  }
}
