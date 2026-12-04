"use client";

import { Download, ExternalLink, Square } from "lucide-react";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ExportButtons, PlaywrightCode } from "@/components/Exports";
import { Pagination } from "@/components/Pagination";
import { api, API_URL, evidence, type Execution, isActive, type Run } from "@/lib/api";
import { usePaged } from "@/lib/paged";
import { useJobStream, useQueries, useQuery, useUI } from "@/lib/store";
import { LiveLog } from "@/components/views/ProjectOverview";
import { A, Badge, Button, Caption, ErrorState, HorizonPanel, Loading, PageHeader, Pre, Progress, Segmented, SectionTitle, Stat, TextLink, Window, pct, when } from "@/components/ui";

type Filter = "all" | "failed" | "flaky" | "needs_review" | "error" | "passed";
const PAGE_SIZE = 25;

export default function RunDetail() {
  const { id } = useParams<{ id: string }>();
  const key = `/api/runs/${id}`;
  const { data: run, error, reload } = useQuery<Run>(key);
  const running = isActive(run?.status);
  useJobStream("runs", running ? Number(id) : null);
  const [filter, setFilter] = useState<Filter>("all");
  const [open, setOpen] = useState<number | null>(null);
  const [cancelling, setCancelling] = useState(false);

  const results = usePaged<Execution>(`/api/runs/${id}/executions`, { status: filter === "all" ? undefined : filter }, PAGE_SIZE);

  // While running, refetch the results on screen each time another test finishes.
  const finished = run ? run.passed + run.failed + run.errored + run.needs_review + run.flaky : 0;
  // The last test's counts and the "completed" status often arrive in one update (progress is streamed once a second),
  // so also refetch once more when a run we were watching ends, or the final result stays missing from the list.
  const watched = useRef(false);
  useEffect(() => {
    if (running) watched.current = true;
    if (finished && (running || watched.current)) useQueries.getState().invalidate(`/api/runs/${id}/executions`);
  }, [running, finished, id]);

  async function cancel() {
    setCancelling(true);
    try {
      await api(`/api/runs/${id}/cancel`, { method: "POST" });
    } catch (e) {
      useUI.getState().toast((e as Error).message);
      setCancelling(false);
    }
  }

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!run) return <Loading />;
  const done = run.passed + run.failed;
  const shot = evidence(run.last_screenshot_url);
  const counts: Record<Filter, number> = { all: run.passed + run.failed + run.errored + run.needs_review + run.flaky, failed: run.failed, flaky: run.flaky, needs_review: run.needs_review, error: run.errored, passed: run.passed };
  const shown = results.items;
  const bad = !running && (run.failed > 0 || run.verdict === "infrastructure_error" || run.verdict === "timed_out");

  return (
    <>
      <PageHeader kicker={<TextLink href={`/projects/${run.project_id}`}>Back to project</TextLink>} title={`Run ${run.id}`}>
        {running ? (
          <Button variant="secondary" onClick={cancel} disabled={cancelling}><Square className="size-4" strokeWidth={1.8} aria-hidden />{cancelling ? "Stopping…" : "Stop run"}</Button>
        ) : (
          <>
            <A href={`${API_URL}/api/runs/${id}/report.html`} target="_blank" rel="noreferrer"><ExternalLink className="size-4" strokeWidth={1.8} aria-hidden />Open report</A>
            <A href={`${API_URL}/api/runs/${id}/report.pdf`}><Download className="size-4" strokeWidth={1.8} aria-hidden />Download PDF</A>
            <ExportButtons base={`/api/runs/${id}`} />
          </>
        )}
      </PageHeader>

      <HorizonPanel seed={running ? 11 : bad ? 3 : 7} glow={running ? 0.85 : 0.5}>
        <p className="flex flex-wrap items-center gap-3 text-[13px]">
          <Badge onDark value={run.verdict} />
          <span className="caption text-white/80">{when(run.started_at)}{run.finished_at && ` to ${when(run.finished_at)}`}</span>
        </p>
        <div className="mt-10 grid grid-cols-2 gap-x-6 gap-y-10 md:grid-cols-3 lg:grid-cols-7">
          <Stat onDark label="Tests" value={run.total} />
          <Stat onDark label="Passed" value={run.passed} />
          <Stat onDark label="Failed" value={run.failed} note="App defects" />
          <Stat onDark label="Flaky" value={run.flaky} note="Failed, then passed on re-run" />
          <Stat onDark label="Questions" value={run.needs_review} note="Need your answer, not bugs" />
          <Stat onDark label="Errors" value={run.errored} note="Automation, not bugs" />
          <Stat onDark label="Success rate" value={done ? pct(run.passed / done) : "—"} />
        </div>
        {running && (
          <div className="mt-12 space-y-3">
            <Progress onDark value={run.progress} label="Run progress" />
            <p className="text-[14px]"><span className="font-[600]">Now running</span> {run.current_test || "starting the browser…"}</p>
            {run.current_url && <p className="truncate text-[12px] text-white/80">{run.current_url}</p>}
          </div>
        )}
        {run.error && <p className="mt-8 font-[600]">{run.error}</p>}
        {run.os_isolated === false && <p className="mt-8 text-[13px]">This browser ran without OS-level isolation; only the egress proxy restricted its network.</p>}
      </HorizonPanel>

      <div className="mt-20 grid gap-x-14 gap-y-16 lg:grid-cols-[minmax(0,1fr)_340px]">
        <section>
          <SectionTitle label="Results">What each test found</SectionTitle>
          <Segmented<Filter>
            label="Filter results"
            value={filter}
            onChange={setFilter}
            options={(["all", "failed", "flaky", "needs_review", "error", "passed"] as const).map((f) => ({ value: f, label: `${f === "error" ? "errors" : f === "needs_review" ? "questions" : f} ${counts[f]}` }))}
          />
          {results.error && <div className="mt-8"><ErrorState message={results.error} onRetry={results.reload} /></div>}
          {shown.length === 0 && !results.loading && !results.placeholder ? (
            <p className="quiet mt-8">{running ? "Results appear here as each test finishes." : "Nothing in this filter."}</p>
          ) : (
            <ul className={`mt-8 border-t border-hairline transition-opacity duration-150 ${results.placeholder ? "opacity-50" : ""}`}>
              {shown.map((e) => <ExecutionRow key={e.id} e={e} open={open === e.id} toggle={() => setOpen(open === e.id ? null : e.id)} />)}
            </ul>
          )}
          <Pagination total={results.total} limit={PAGE_SIZE} offset={results.offset} onChange={results.setOffset} noun="results" busy={results.placeholder} />
        </section>
        <aside className="space-y-10">
          <div>
            <Caption className="mb-3 text-ink-soft">{running ? "Browser now" : "Last screenshot"}</Caption>
            <Window title={run.current_test.split(" ")[0] || "browser"}>
              {shot ? (
                // eslint-disable-next-line @next/next/no-img-element -- evidence is served by the API
                <img src={shot} alt="Latest browser screenshot" className="w-full bg-white" />
              ) : (
                <p className="px-4 py-10 text-[12px] text-[#8c8c89]">No screenshot yet.</p>
              )}
            </Window>
          </div>
          <div>
            <Caption className="mb-3 text-ink-soft">Log</Caption>
            <LiveLog lines={run.log} title={`run_${run.id}.log`} />
          </div>
        </aside>
      </div>
    </>
  );
}

function ExecutionRow({ e, open, toggle }: { e: Execution; open: boolean; toggle: () => void }) {
  const shot = evidence(e.screenshot_url);
  return (
    <li className="border-b border-hairline-soft">
      <button className="grid w-full grid-cols-[auto_1fr_auto] items-start gap-x-4 py-5 text-left transition-colors hover:bg-surface-soft/60 sm:px-2" onClick={toggle} aria-expanded={open}>
        <Badge value={e.status} />
        <span className="min-w-0">
          <span className="caption mr-3 align-middle text-ink-soft">{e.test_key}</span>
          <span className={e.status === "passed" ? "font-normal" : "font-[600]"}>{e.test_title}</span>
          {e.error_message && <span className="mt-1.5 block text-[13px] wrap-break-word text-ink-soft">{e.error_message}</span>}
        </span>
        <span className="font-mono text-[11px] tabular-nums text-ink-soft">{(e.duration_ms / 1000).toFixed(1)}s</span>
      </button>
      {open && (
        <div className="space-y-6 pb-8 text-[14px] sm:px-2">
          {e.attempts.length > 1 && (
            <p className="text-[13px]" data-testid="attempts">
              <span className="font-[600]">{e.reproducibility === "reproducible" ? "Reproduced" : e.reproducibility === "intermittent" ? "Intermittent" : e.reproducibility === "infrastructure" ? "Automation kept failing" : "Inconclusive"}:</span>{" "}
              {e.attempts.map((a) => a.status).join(", ")} <span className="text-ink-soft">({e.attempts.length} attempts, each from a clean browser)</span>
            </p>
          )}
          <ol className="space-y-3">
            {e.step_results.map((s) => (
              <li key={s.index} className="grid grid-cols-[auto_1fr] gap-3">
                <Badge value={s.status} />
                <span className="min-w-0">
                  <span className="font-[500]">{s.description || s.action}</span>
                  {s.detail !== "done" && <span className="mt-0.5 block text-[13px] wrap-break-word text-ink-soft">{s.detail}</span>}
                </span>
              </li>
            ))}
          </ol>
          {e.bug_id && <TextLink href={`/bugs/${e.bug_id}`}>Open bug {e.bug_id}</TextLink>}
          {e.console_errors.length > 0 && <div><Caption className="mb-2 text-ink-soft">Console</Caption><Pre>{e.console_errors.join("\n")}</Pre></div>}
          {e.network_failures.length > 0 && (
            <div><Caption className="mb-2 text-ink-soft">Failed requests</Caption><Pre>{e.network_failures.map((n) => `${n.method} ${n.url}  ${n.status ?? n.failure}`).join("\n")}</Pre></div>
          )}
          <p className="quiet truncate">Ended on {e.final_url}</p>
          {e.test_case_id && <PlaywrightCode testCaseId={e.test_case_id} />}
          {shot && (
            <Window title={`after ${e.test_key}`} className="max-w-xl">
              {/* eslint-disable-next-line @next/next/no-img-element -- evidence is served by the API */}
              <img src={shot} alt={`Screenshot after ${e.test_key}`} className="w-full bg-white" />
            </Window>
          )}
        </div>
      )}
    </li>
  );
}
