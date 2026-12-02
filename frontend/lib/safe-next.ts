/** Only same-site paths: "/projects/3" yes; "//evil.com", "https://evil.com" and "/login" no. */
export function safeNext(value: string | null | undefined, fallback = "/dashboard") {
  return value && value.startsWith("/") && !value.startsWith("//") && !value.startsWith("/login") ? value : fallback;
}
