"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import type { Dashboard } from "@/lib/api";
import { useQuery } from "@/lib/store";
import { Badge, ButtonLink, Empty, ErrorState, HorizonPanel, Loading, PageHeader, SectionTitle, Stat, TextLink, pct, when } from "@/components/ui";

const SEVERITIES = ["critical", "high", "medium", "low"] as const;
// Solid colors (not the faint state tints) so the bar reads on both canvases.
const SEV_BAR: Record<string, string> = { critical: "bg-ink", high: "bg-[#e5735a]", medium: "bg-[#d6b04a]", low: "bg-ink-soft/40" };

export default function DashboardPage() {
  const { data, error, loading, reload } = useQuery<Dashboard>("/api/dashboard");

  return (
    <>
      <PageHeader
        label="Overview"
        title="Dashboard"
        lead={data && data.projects > 0 ? `${data.projects} project${data.projects === 1 ? "" : "s"}, ${data.test_runs} test run${data.test_runs === 1 ? "" : "s"}, ${data.test_cases} test cases.` : undefined}
      >
        <ButtonLink href="/projects/new"><Plus className="size-4" strokeWidth={1.8} aria-hidden />New project</ButtonLink>
      </PageHeader>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && <Loading />}
      {data && data.projects === 0 && (
        <Empty title="Give TestPilot a website" action={<ButtonLink href="/projects/new">Create your first project</ButtonLink>}>
          It explores the site in a real browser, works out what to test, runs the tests and reports what is broken, with screenshots and logs as proof.
        </Empty>
      )}
      {data && data.projects > 0 && (
        <div className="space-y-20">
          <HorizonPanel seed={7}>
            <p className="caption mb-10 text-white/80">Across all projects</p>
            <div className="grid grid-cols-2 gap-x-6 gap-y-10 md:grid-cols-4">
              <Stat onDark label="Success rate" value={pct(data.success_rate)} note="Passed out of passed + failed" />
              <Stat onDark label="Tests passed" value={data.passed} />
              <Stat onDark label="Tests failed" value={data.failed} note={data.errored ? `Plus ${data.errored} automation errors, not counted as bugs` : undefined} />
              <Stat onDark label="Open bugs" value={data.open_bugs} note={data.needs_review ? `Plus ${data.needs_review} question(s) waiting for your answer` : undefined} />
            </div>
          </HorizonPanel>

          <div className="grid gap-x-16 gap-y-16 lg:grid-cols-[1fr_300px]">
            <section>
              <SectionTitle label="Activity" aside={<TextLink href="/runs">All runs</TextLink>}>
                What ran recently
              </SectionTitle>
              {data.recent_activity.length === 0 ? (
                <p className="quiet">Nothing has run yet.</p>
              ) : (
                <ul className="border-t border-hairline">
                  {data.recent_activity.map((a) => (
                    <li key={`${a.kind}-${a.id}`} className="border-b border-hairline-soft">
                      <Link
                        href={a.kind === "run" ? `/runs/${a.id}` : `/projects/${a.project_id}`}
                        className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5 py-5 transition-colors hover:bg-surface-soft/60 sm:grid-cols-[130px_1fr_auto]"
                      >
                        <span className="caption text-ink-soft">{a.kind === "run" ? `Run ${a.id}` : `Exploration ${a.id}`}</span>
                        <span className="order-3 col-span-2 text-[14px] sm:order-none sm:col-span-1">
                          <span className="font-[500]">{a.project}</span> <span className="quiet">{a.summary}, {when(a.at)}</span>
                        </span>
                        <Badge value={a.status} />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section>
              <SectionTitle label="Triage" aside={<TextLink href="/bugs">Open bugs</TextLink>}>
                By severity
              </SectionTitle>
              <SeverityBreakdown counts={data.bugs_by_severity} />
              <dl className="mt-12 grid grid-cols-2 gap-y-6 border-t border-hairline pt-8">
                {[
                  ["Explorations", data.explorations],
                  ["Test cases", data.test_cases],
                ].map(([k, v]) => (
                  <div key={k}>
                    <dd className="text-[28px] leading-none font-[200] tracking-[-0.04em] tabular-nums">{v}</dd>
                    <dt className="mt-2 text-[13px]">{k}</dt>
                  </div>
                ))}
              </dl>
            </section>
          </div>
        </div>
      )}
    </>
  );
}

function SeverityBreakdown({ counts }: { counts: Record<string, number> }) {
  const total = SEVERITIES.reduce((s, k) => s + (counts[k] ?? 0), 0);
  if (!total) return <p className="quiet">None open.</p>;
  return (
    <>
      <div className="flex h-2 gap-0.5 overflow-hidden rounded-full" aria-hidden>
        {SEVERITIES.map((s) => (counts[s] ? <div key={s} className={SEV_BAR[s]} style={{ width: `${(counts[s] / total) * 100}%` }} /> : null))}
      </div>
      <ul className="mt-5 space-y-2.5">
        {SEVERITIES.map((s) => (
          <li key={s} className="flex items-center gap-3 text-[14px]">
            <span className={`size-2.5 rounded-full ${SEV_BAR[s]}`} aria-hidden />
            <span className={counts[s] ? "font-[500]" : "text-ink-soft"}>{s}</span>
            <span className="ml-auto tabular-nums">{counts[s] ?? 0}</span>
          </li>
        ))}
      </ul>
    </>
  );
}
