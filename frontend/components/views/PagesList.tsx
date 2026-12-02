"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import type { PageSummary } from "@/lib/api";
import { Pagination } from "@/components/Pagination";
import { useDebounced } from "@/lib/hooks";
import { usePaged } from "@/lib/paged";
import { Badge, Empty, ErrorState, Loading, Table, SearchInput } from "@/components/ui";

const PAGE_SIZE = 20;

export default function PagesList() {
  const { id } = useParams<{ id: string }>();
  const [q, setQ] = useState("");
  const search = useDebounced(q.trim());
  const list = usePaged<PageSummary>(`/api/projects/${id}/pages`, { search }, PAGE_SIZE);
  const { error, loading, reload, items: shown, total, placeholder } = list;

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (loading) return <Loading />;
  if (total === 0 && search === "") return <Empty title="No pages discovered yet">Start an exploration from the Overview tab.</Empty>;

  return (
    <>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <p className="text-[14px]">{search ? `${total} of the pages match.` : `${total} pages from the latest exploration.`}</p>
        <label className="w-full max-w-xs">
          <span className="sr-only">Filter pages</span>
          <SearchInput placeholder="Filter by URL, title or type" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
      </div>
      <div className={`transition-opacity duration-150 ${placeholder ? "opacity-50" : ""}`}>
      <Table head={["Page", "Type", "HTTP", "Links", "Forms", "Fields", "Buttons", "Seen while exploring"]} minWidth={860}>
        {shown.map((p) => {
          const issues = [
            p.counts.console_errors && `${p.counts.console_errors} console error${p.counts.console_errors > 1 ? "s" : ""}`,
            p.counts.failed_requests && `${p.counts.failed_requests} failed request${p.counts.failed_requests > 1 ? "s" : ""}`,
            p.counts.a11y_violations && `${p.counts.a11y_violations} a11y rule${p.counts.a11y_violations > 1 ? "s" : ""}`,
          ].filter(Boolean);
          return (
            <tr key={p.id}>
              <td className="max-w-[340px]">
                <Link href={`/projects/${id}/pages/${p.id}`} className="font-[480] underline decoration-hairline underline-offset-4 hover:decoration-ink">
                  {p.title || "Untitled page"}
                </Link>
                <div className="quiet truncate">{p.url}</div>
              </td>
              <td><Badge value={p.page_type} /></td>
              <td className={`tabular-nums ${p.http_status && p.http_status >= 400 ? "font-[540]" : ""}`}>
                {p.http_status ?? "—"}
                {p.http_status && p.http_status >= 400 && <Badge value="failed" className="ml-2" />}
              </td>
              <td className="tabular-nums">{p.counts.links}</td>
              <td className="tabular-nums">{p.counts.forms}</td>
              <td className="tabular-nums">{p.counts.inputs}</td>
              <td className="tabular-nums">{p.counts.buttons}</td>
              <td className="text-[13px]">{issues.length ? issues.map((i) => <div key={String(i)}>{i}</div>) : <span className="font-[320]">nothing</span>}</td>
            </tr>
          );
        })}
      </Table>
      </div>
      {shown.length === 0 && <p className="quiet mt-6">No page matches &ldquo;{search}&rdquo;.</p>}
      <Pagination total={total} limit={PAGE_SIZE} offset={list.offset} onChange={list.setOffset} noun="pages" busy={placeholder} />
    </>
  );
}
