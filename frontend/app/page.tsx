import Link from "next/link";
import { FeatureStage, type Feature } from "@/components/landing/FeatureStage";
import { Arcs, Glyph, Horizon } from "@/components/landing/Visuals";
import { LogoMark } from "@/components/Logo";
import { ThemeToggle } from "@/components/Theme";

const shell = "mx-auto w-full max-w-[1240px] px-5 sm:px-8";
const label = "caption text-ink-soft";
// The hero and footer are dark in both themes, so the logo takes its dark-theme colours there.
const darkLogo = "size-5 [--ink:#f2f2f0] [--tint-accent:#12302c]";
const pill =
  "inline-flex min-h-11 items-center justify-center rounded-full px-6 text-[15px] font-[500] tracking-[-0.1px] whitespace-nowrap transition-[opacity,background-color,transform] duration-150 active:scale-[0.97]";

const FEATURES: Feature[] = [
  {
    title: "Explore",
    body: "A real browser walks your site and records every page, link, form, button and menu, plus its accessibility tree. It stays on your domain and inside crawl limits.",
    shot: "/shots/explore.png",
    alt: "TestPilot exploring a site: a live log lists each page as it is inventoried",
    chrome: "explorer",
  },
  {
    title: "Plan",
    body: "Rules write tests for links, forms, validation, buttons, phone and tablet layouts and accessibility. An AI model adds journeys and edge cases, and every step it proposes is checked against an allowlist.",
    shot: "/shots/plan.png",
    alt: "A list of generated test cases with category, priority and on/off switches",
    chrome: "test_cases",
  },
  {
    title: "Verify",
    body: "Each test runs in the browser and passes only if its checks pass. If the browser itself misbehaves, that is reported as an automation error, never as a bug in your site.",
    shot: "/shots/verify.png",
    alt: "A test run in progress with pass and fail counts and the current browser screenshot",
    chrome: "live_run",
  },
  {
    title: "Report",
    body: "One bug per underlying problem, with a screenshot, console output, failed requests and steps to reproduce. Download the run as an HTML file or a PDF.",
    shot: "/shots/report.png",
    alt: "A bug page showing what failed, steps to reproduce and a screenshot at failure",
    chrome: "bug_detail",
  },
];

const CATCHES = [
  { text: "Broken links", cls: "text-[22px] font-[700] tracking-[-0.5px]" },
  { text: "JAVASCRIPT ERRORS", cls: "caption text-[12px] tracking-[2px]" },
  { text: "Failed API calls", cls: "text-[22px] font-[200] italic" },
  {
    text: "Overflow on phones",
    cls: "text-[20px] font-[500] tracking-[-0.3px]",
  },
  { text: "MISSING VALIDATION", cls: "caption text-[12px] tracking-[2px]" },
  { text: "WCAG violations", cls: "text-[22px] font-[800] tracking-[-1px]" },
  { text: "Console errors", cls: "text-[22px] font-[300] tracking-[-0.3px]" },
  { text: "HTTP 404 and 500", cls: "font-mono text-[17px] font-[500]" },
];

const POINTS = [
  {
    glyph: "browser" as const,
    title: "A real browser",
    body: "Chrome, driven through agent-browser, with an isolated session for every run.",
  },
  {
    glyph: "model" as const,
    title: "Your choice of model",
    body: "Gemini, NVIDIA or any OpenAI-compatible endpoint. Rule-based tests need no model at all.",
  },
  {
    glyph: "shield" as const,
    title: "Careful by default",
    body: "It blocks private networks and skips destructive links. Tests that send form data stay off until you switch them on.",
  },
  {
    glyph: "report" as const,
    title: "Reports you can send",
    body: "A self-contained HTML file or a PDF, with the screenshot and steps for every bug.",
  },
];

export default function Landing() {
  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-full focus:bg-ink focus:px-4 focus:py-2 focus:text-canvas"
      >
        Skip to content
      </a>

      {/* ---------- hero ---------- */}
      <header className="relative m-3 flex min-h-[min(94svh,860px)] flex-col overflow-hidden rounded-[var(--radius-xl)] bg-terminal text-white sm:m-4">
        <Horizon seed={7} className="absolute inset-0" />
        <div
          className="absolute inset-0 bg-gradient-to-b from-[#080c1a]/60 via-[#080c1a]/10 to-transparent"
          aria-hidden
        />
        <nav
          aria-label="Primary"
          className="relative grid grid-cols-3 items-center px-5 pt-6 sm:px-8"
        >
          <span />
          <Link
            href="/"
            className="flex items-center justify-center gap-2 text-[16px] font-[600] tracking-[-0.2px]"
          >
            <LogoMark className={darkLogo} />
            TestPilot
          </Link>
          <Link
            href="/dashboard"
            className="justify-self-end rounded-full bg-black/45 px-4 py-2 text-[14px] font-[500] transition-colors hover:bg-black/65"
          >
            Open app
          </Link>
        </nav>
        <div className="relative flex flex-1 flex-col items-center justify-center px-5 pt-10 pb-24 text-center sm:px-8">
          <h1
            id="main"
            className="rise max-w-[15ch] text-[clamp(40px,7.4vw,84px)] leading-[1.02] font-[300] tracking-[-0.045em] text-balance [text-shadow:0_2px_40px_rgba(8,12,26,0.6)]"
          >
            Give it a website and it finds what&rsquo;s broken
          </h1>
          <p className="rise mt-6 max-w-[46ch] text-pretty text-[17px] leading-[1.55] font-[400] text-white/90 [animation-delay:120ms] [text-shadow:0_1px_20px_rgba(8,12,26,0.7)]">
            TestPilot explores your site in a real browser, writes tests and
            runs them. Every failure is filed as a bug with a screenshot and
            logs.
          </p>
          <div className="rise mt-9 flex flex-wrap items-center justify-center gap-3 [animation-delay:240ms]">
            <Link
              href="/projects/new"
              className={`${pill} bg-white text-[#0d0d0d] hover:opacity-90`}
            >
              Test your first site
            </Link>
            <a
              href="#how"
              className={`${pill} bg-black/45 text-white hover:bg-black/65`}
            >
              See how it works
            </a>
          </div>
        </div>
      </header>

      <main>
        {/* ---------- the method ---------- */}
        <section
          className={`${shell} grid gap-8 py-24 md:grid-cols-[200px_1fr] md:py-32`}
        >
          <h2 className={label}>The method</h2>
          <p className="max-w-[28ch] text-[clamp(24px,3.1vw,36px)] leading-[1.25] font-[300] tracking-[-0.03em] text-pretty md:max-w-[34ch]">
            An AI plans the tests and explains the failures, while a
            deterministic engine decides what passed. It only marks something as
            working when a browser check has proved it.
          </p>
        </section>

        {/* ---------- what it catches ---------- */}
        <section
          aria-label="What TestPilot catches"
          className="border-y border-hairline py-9"
        >
          <p className={`${shell} ${label} mb-6`}>What it catches</p>
          <div className="relative overflow-hidden [mask-image:linear-gradient(90deg,transparent,#000_8%,#000_92%,transparent)]">
            <ul className="marquee-track flex w-max items-center gap-14 pr-14">
              {[...CATCHES, ...CATCHES].map((c, i) => (
                <li
                  key={i}
                  aria-hidden={i >= CATCHES.length}
                  className={`whitespace-nowrap ${c.cls}`}
                >
                  {c.text}
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* ---------- how it works ---------- */}
        <section id="how" className={`${shell} scroll-mt-8 py-24 md:py-32`}>
          <p className={`${label} mb-5`}>How it works</p>
          <h2 className="mb-14 max-w-[18ch] text-[clamp(30px,4vw,48px)] leading-[1.08] font-[300] tracking-[-0.04em] text-balance md:mb-20">
            From a URL to a bug report
          </h2>
          <FeatureStage features={FEATURES} />
        </section>

        {/* ---------- statement band ---------- */}
        <section
          aria-label="Principle"
          className="relative mx-3 flex min-h-[340px] items-center justify-center overflow-hidden rounded-[var(--radius-xl)] bg-terminal px-6 py-24 text-center text-white sm:mx-4 md:min-h-[420px]"
        >
          <Horizon seed={19} glow={0.8} className="absolute inset-0" />
          <div className="absolute inset-0 bg-[#080c1a]/35" aria-hidden />
          <p className="relative max-w-[20ch] text-[clamp(30px,4.6vw,56px)] leading-[1.08] font-[300] tracking-[-0.04em] text-balance [text-shadow:0_2px_36px_rgba(8,12,26,0.6)]">
            Every pass is backed by a check that ran in the browser.
          </p>
        </section>

        {/* ---------- evidence ---------- */}
        <section
          className={`${shell} grid items-center gap-12 py-24 md:py-32 lg:grid-cols-[minmax(0,380px)_minmax(0,1fr)] lg:gap-16`}
        >
          <div>
            <p className={`${label} mb-5`}>Evidence</p>
            <h2 className="mb-12 max-w-[14ch] text-[clamp(28px,3.6vw,42px)] leading-[1.1] font-[300] tracking-[-0.04em] text-balance">
              Every test is a few lines you can read
            </h2>
            <dl>
              {[
                [
                  "Fixed vocabulary",
                  "Steps come from a short allowlist. A model cannot make the browser do anything outside it.",
                ],
                [
                  "What gets checked",
                  "Tests assert status codes, console errors, failed requests, overflow, validation and accessibility in the page.",
                ],
                [
                  "Grouped by cause",
                  "If ten tests hit the same broken link or script error, you get one bug, marked as seen ten times.",
                ],
              ].map(([t, b]) => (
                <div key={t} className="border-t border-hairline py-5">
                  <dt className="text-[17px] font-[500] tracking-[-0.2px]">
                    {t}
                  </dt>
                  <dd className="quiet mt-1.5 max-w-sm text-[15px]">{b}</dd>
                </div>
              ))}
            </dl>
          </div>

          <div className="relative min-w-0 overflow-hidden rounded-[var(--radius-xl)] bg-terminal p-4 sm:p-9">
            <Arcs className="absolute inset-0 size-full" />
            <figure className="relative rounded-[14px] border border-white/12 bg-[#101010] shadow-[0_30px_80px_rgba(0,0,0,0.5)]">
              <div className="flex h-8 items-center gap-1.5 border-b border-white/10 px-3.5">
                <span className="size-2 rounded-full bg-[#ff6159]" />
                <span className="size-2 rounded-full bg-[#ffbd2e]" />
                <span className="size-2 rounded-full bg-[#28c940]" />
                <figcaption className="caption ml-auto text-[10px] text-[#8c8c89]">
                  test_case.json · sample
                </figcaption>
              </div>
              <pre className="overflow-x-auto p-4 font-mono whitespace-pre-wrap wrap-break-word sm:whitespace-pre text-[11.5px] leading-[1.7] text-[#c9c9c6] sm:p-5 sm:text-[12.5px]">
                <code>
                  <C>{"// Invalid email is rejected, on a sign-up form"}</C>
                  {"\n"}
                  <K>fill</K> <S>{'"#su-name"'}</S> <S>{'"Test User"'}</S>
                  {"\n"}
                  <K>fill</K> <S>{'"#su-email"'}</S> <S>{'"not-an-email"'}</S>
                  {"\n"}
                  <K>observe</K>
                  {"\n"}
                  <K>click</K> <S>{'"button[type=submit]"'}</S>
                  {"\n"}
                  <K>assert_field_invalid</K> <S>{'"#su-email"'}</S>
                  {"\n"}
                  <K>assert_no_success_feedback</K>
                  {"\n\n"}
                  <span className="text-[#ff7b6b]">failed:</span>{" "}
                  {"Form was submitted with"}
                  {"\n"}
                  {"        'not-an-email'; the input was not rejected"}
                  {"\n\n"}
                  <C>{"// Max length 40 enforced: Name"}</C>
                  {"\n"}
                  <K>fill</K> <S>{'"#su-name"'}</S>{" "}
                  <S>{'"aaaaaaaaaaaaaaaaaaaaaaaa…"'}</S>
                  {"\n"}
                  <K>assert_max_length</K> <S>{'"#su-name"'}</S> <S>{'"40"'}</S>
                  {"\n\n"}
                  <P>passed:</P> {"Field holds 40 characters (limit 40)"}
                  {"\n\n"}
                  <C>{"// No horizontal overflow on mobile"}</C>
                  {"\n"}
                  <K>set_viewport</K> <S>375</S> <S>812</S>
                  {"\n"}
                  <K>assert_no_horizontal_overflow</K>
                  {"\n\n"}
                  <P>passed:</P> {"Page width 375px in a 375px viewport"}
                </code>
              </pre>
            </figure>
          </div>
        </section>

        {/* ---------- careful by default ---------- */}
        <section className={`${shell} py-12 md:py-20`}>
          <p className={`${label} mb-5`}>Safety and setup</p>
          <h2 className="mb-14 max-w-[16ch] text-[clamp(28px,3.6vw,42px)] leading-[1.1] font-[300] tracking-[-0.04em] text-balance">
            What to expect when you test your site
          </h2>
          <ul className="grid gap-x-8 gap-y-12 sm:grid-cols-2 lg:grid-cols-4">
            {POINTS.map((p) => (
              <li key={p.title} className="border-t border-hairline pt-6">
                <span className="mb-10 block text-ink-soft">
                  <Glyph name={p.glyph} />
                </span>
                <h3 className="text-[17px] font-[500] tracking-[-0.2px]">
                  {p.title}
                </h3>
                <p className="quiet mt-2 text-[15px]">{p.body}</p>
              </li>
            ))}
          </ul>
        </section>
      </main>

      {/* ---------- closing call to action and footer: one inset panel, like the hero ---------- */}
      <footer className="mx-3 mt-12 mb-3 overflow-hidden rounded-[var(--radius-xl)] bg-terminal text-white sm:mx-4 sm:mb-4 rounded-bl-none rounded-br-none">
        <section aria-label="Get started" className="relative overflow-hidden">
          <Horizon seed={4} glow={0.7} className="absolute inset-0" />
          <div className="absolute inset-0 bg-[#080c1a]/45" aria-hidden />
          <div
            className={`${shell} relative flex min-h-[420px] flex-col items-start justify-center py-24 sm:items-end sm:text-right md:min-h-[520px]`}
          >
            <h2 className="max-w-[16ch] text-[clamp(32px,5vw,60px)] leading-[1.05] font-[300] tracking-[-0.045em] text-balance [text-shadow:0_2px_36px_rgba(8,12,26,0.6)]">
              Find out what&rsquo;s broken before your users do
            </h2>
            <p className="mt-6 max-w-[46ch] text-[17px] leading-[1.55] text-white/90 text-pretty [text-shadow:0_1px_20px_rgba(8,12,26,0.7)]">
              Point TestPilot at a site you own and get a list of what is
              broken, with a screenshot and the steps to reproduce each problem.
            </p>
            <Link
              href="/projects/new"
              className={`${pill} mt-9 bg-white text-[#0d0d0d] hover:opacity-90`}
            >
              Create a project
            </Link>
            <p className="mt-5 text-[14px] text-white/80 [text-shadow:0_1px_16px_rgba(8,12,26,0.7)]">
              Only test sites you own or have permission to test.
            </p>
          </div>
        </section>

        <div className="border-t border-white/10">
          <div
            className={`${shell} grid items-center justify-items-center gap-4 py-6 lg:grid-cols-[1fr_auto_1fr]`}
          >
            <Link
              href="/"
              className="flex min-h-11 items-center gap-2 text-[16px] font-[600] tracking-[-0.2px] lg:justify-self-start"
            >
              <LogoMark className={darkLogo} />
              TestPilot
            </Link>
            <nav aria-label="Footer" className="flex gap-6 text-[14px]">
              {[
                ["Dashboard", "/dashboard"],
                ["Projects", "/projects"],
                ["Settings", "/settings"],
              ].map(([t, href]) => (
                <Link
                  key={href}
                  href={href}
                  className="inline-flex min-h-11 items-center underline-offset-4 hover:underline"
                >
                  {t}
                </Link>
              ))}
            </nav>
            <div className="flex flex-wrap items-center justify-center gap-4 lg:justify-self-end">
              <ThemeToggle />
              {/* <p className="text-[13px] text-white/65">© 2026 TestPilot</p> */}
            </div>
          </div>
        </div>
      </footer>
    </>
  );
}

function C({ children }: { children: React.ReactNode }) {
  return <span className="text-[#8c8c89]">{children}</span>;
}
function P({ children }: { children: React.ReactNode }) {
  return <span className="text-[#6fd08c]">{children}</span>;
}
function K({ children }: { children: React.ReactNode }) {
  return <span className="text-[#3fd9b8]">{children}</span>;
}
function S({ children }: { children: React.ReactNode }) {
  return <span className="text-[#e3b778]">{children}</span>;
}
