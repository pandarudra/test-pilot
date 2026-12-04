"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Pagination } from "@/components/Pagination";
import { API_URL, type Run } from "@/lib/api";
import { usePaged } from "@/lib/paged";
import { Badge, ErrorState, Loading, Table, when } from "@/components/ui";

const link = "underline decoration-hairline underline-offset-4 hover:decoration-ink";

export function RunsTable({ runs, reports = false, showProject = false }: { runs: Run[]; reports?: boolean; showProject?: boolean }) {
  return (
    <Table head={["Run", ...(showProject ? ["Project"] : []), "Status", "Result", "Started", ...(reports ? ["Report"] : [])]}>
      {runs.map((r) => (
        <tr key={r.id}>
          <td><Link href={`/runs/${r.id}`} className={`font-[480] ${link}`}>Run #{r.id}</Link></td>
          {showProject && <td><Link href={`/projects/${r.project_id}`} className={link}>{r.project_name}</Link></td>}
          <td><Badge value={r.verdict} /></td>
          <td className="tabular-nums">
            <span className="font-[480]">{r.passed}</span>/{r.total} passed
            {r.failed > 0 && <span className="font-[540]">, {r.failed} failed</span>}
            {r.flaky > 0 && <span className="font-[320]">, {r.flaky} flaky</span>}
            {r.needs_review > 0 && <span className="font-[320]">, {r.needs_review} to answer</span>}
            {r.errored > 0 && <span className="font-[320]">, {r.errored} errors</span>}
          </td>
          <td className="font-[320]">{when(r.started_at ?? r.created_at)}</td>
          {reports && (
            <td className="space-x-4 whitespace-nowrap">
              <a className={link} href={`${API_URL}/api/runs/${r.id}/report.html`} target="_blank" rel="noreferrer">View</a>
              <a className={link} href={`${API_URL}/api/runs/${r.id}/report.html?download=1`}>HTML</a>
              <a className={link} href={`${API_URL}/api/runs/${r.id}/report.pdf`}>PDF</a>
              <a className={link} href={`${API_URL}/api/runs/${r.id}/report.xlsx`}>Excel</a>
              <a className={link} href={`${API_URL}/api/runs/${r.id}/report.spec.ts`}>Playwright</a>
            </td>
          )}
        </tr>
      ))}
    </Table>
  );
}

const PAGE_SIZE = 20;

/** A paged list of runs: all of them (`/api/runs`), finished ones only (reports), or one project's. */
export function PagedRuns({
  base,
  params = {},
  reports = false,
  showProject = false,
  empty,
}: {
  base: string;
  params?: Record<string, string | boolean>;
  reports?: boolean;
  showProject?: boolean;
  empty: ReactNode;
}) {
  const list = usePaged<Run>(base, params, PAGE_SIZE);
  if (list.error) return <ErrorState message={list.error} onRetry={list.reload} />;
  if (list.loading) return <Loading />;
  if (list.total === 0) return <>{empty}</>;
  return (
    <>
      <div className={`transition-opacity duration-150 ${list.placeholder ? "opacity-50" : ""}`}>
        <RunsTable runs={list.items} reports={reports} showProject={showProject} />
      </div>
      <Pagination total={list.total} limit={PAGE_SIZE} offset={list.offset} onChange={list.setOffset} noun="runs" busy={list.placeholder} />
    </>
  );
}
