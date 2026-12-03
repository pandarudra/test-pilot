"use client";

import { Check, EyeOff, RotateCcw } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Pagination } from "@/components/Pagination";
import type { Bug, BugStatus } from "@/lib/api";
import { setBugStatus } from "@/lib/actions";
import { useDebounced } from "@/lib/hooks";
import { usePaged } from "@/lib/paged";
import { Badge, Empty, ErrorState, Loading, Segmented, inputCls, when, SearchInput } from "@/components/ui";

const PAGE_SIZE = 20;
const selects = {
  severity: ["critical", "high", "medium", "low"],
  category: ["functional", "ui", "navigation", "network", "validation", "accessibility", "performance"],
};

export function BugsList({ projectId }: { projectId?: string }) {
  const [filters, setFilters] = useState({ severity: "", category: "", status: "open", search: "" });
  const search = useDebounced(filters.search.trim());
  const list = usePaged<Bug>("/api/bugs", { ...filters, search, project_id: projectId }, PAGE_SIZE);
  const { error, loading, reload, items, total, placeholder } = list;
  const set = (k: keyof typeof filters, v: string) => setFilters({ ...filters, [k]: v });

  return (
    <>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <Segmented
          label="Status"
          value={filters.status}
          onChange={(v) => set("status", v)}
          options={[
            { value: "open", label: "Open" },
            { value: "needs_review", label: "Questions" },
            { value: "resolved", label: "Resolved" },
            { value: "ignored", label: "Ignored" },
            { value: "", label: "All" },
          ]}
        />
        <label className="w-full max-w-60">
          <span className="sr-only">Search bugs</span>
          <SearchInput placeholder="Search titles" value={filters.search} onChange={(e) => set("search", e.target.value)} />
        </label>
        {(Object.keys(selects) as (keyof typeof selects)[]).map((k) => (
          <label key={k}>
            <span className="sr-only">{k}</span>
            <select className={inputCls} value={filters[k]} onChange={(e) => set(k, e.target.value)}>
              <option value="">Any {k}</option>
              {selects[k].map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          </label>
        ))}
      </div>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && <Loading />}
      {!loading && list.page && total === 0 && (
        <Empty title={filters.status === "needs_review" ? "No open questions" : filters.status === "open" && !search && !filters.severity && !filters.category ? "No open bugs" : "No bugs match these filters"}>
          A bug appears here when one of a test&rsquo;s checks fails in the browser.
        </Empty>
      )}
      {total > 0 && (
        <>
          <ul className={`border-t border-hairline transition-opacity duration-150 ${placeholder ? "opacity-50" : ""}`}>
            {items.map((b) => <BugRow key={b.id} bug={b} />)}
          </ul>
          <Pagination total={total} limit={PAGE_SIZE} offset={list.offset} onChange={list.setOffset} noun="bugs" busy={placeholder} />
        </>
      )}
    </>
  );
}

function BugRow({ bug }: { bug: Bug }) {
  const action = (status: BugStatus, label: string, Icon: LucideIcon) => (
    <button
      onClick={() => setBugStatus(bug, status)}
      className="inline-flex min-h-9 items-center gap-1.5 rounded-full px-3 text-[12px] font-[500] ring-1 ring-hairline transition-colors ring-inset hover:bg-surface-soft hover:ring-ink"
    >
      <Icon className="size-3.5" strokeWidth={1.8} aria-hidden />
      {label}
    </button>
  );
  return (
    <li className="grid gap-x-6 gap-y-3 border-b border-hairline-soft py-4 sm:px-2 md:grid-cols-[1fr_auto]">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge value={bug.severity} />
          <Badge value={bug.category} />
          <Badge value={bug.classification} />
          {bug.status !== "open" && <Badge value={bug.status} />}
          <span className="ml-1 text-[13px] font-[320]">
            {bug.occurrences > 1 ? `seen ${bug.occurrences} times, last ` : ""}
            {when(bug.last_seen)}
          </span>
        </div>
        <Link href={`/bugs/${bug.id}`} className="mt-2 block font-[540] wrap-break-word underline decoration-transparent underline-offset-4 transition-colors hover:decoration-ink">
          {bug.title}
        </Link>
        <div className="quiet truncate">{bug.affected_url}</div>
      </div>
      <div className="flex items-start gap-2 md:justify-end">
        {bug.status === "needs_review" ? (
          <>
            <Link href={`/bugs/${bug.id}`} className="inline-flex min-h-9 items-center rounded-full bg-ink px-3 text-[12px] font-[500] text-canvas">Answer</Link>
            {action("ignored", "Works as intended", Check)}
          </>
        ) : bug.status === "open" ? (
          <>
            {action("resolved", "Resolve", Check)}
            {action("ignored", "Ignore", EyeOff)}
          </>
        ) : (
          action("open", "Reopen", RotateCcw)
        )}
      </div>
    </li>
  );
}
