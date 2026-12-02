"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Pagination } from "@/components/Pagination";
import type { Project } from "@/lib/api";
import { useDebounced } from "@/lib/hooks";
import { usePaged } from "@/lib/paged";
import { Badge, ButtonLink, Empty, ErrorState, Loading, PageHeader, SearchInput } from "@/components/ui";

const PAGE_SIZE = 12;

export default function ProjectsPage() {
  const [q, setQ] = useState("");
  const search = useDebounced(q.trim());
  const list = usePaged<Project>("/api/projects", { search }, PAGE_SIZE);
  const { error, loading, reload, items: shown, total, placeholder } = list;
  const data = list.page;
  const searching = search !== "";

  return (
    <>
      <PageHeader label="Workspace" title="Projects" lead="One project per website you are authorized to test.">
        <ButtonLink href="/projects/new"><Plus className="size-4" strokeWidth={1.8} aria-hidden />New project</ButtonLink>
      </PageHeader>
      {error && <ErrorState message={error} onRetry={reload} />}
      {loading && <Loading />}
      {data && total === 0 && !searching && (
        <Empty title="No projects yet" action={<ButtonLink href="/projects/new">Create a project</ButtonLink>}>
          Add a site you own or have permission to test. TestPilot explores it and builds the tests from what it finds.
        </Empty>
      )}
      {data && (total > 0 || searching) && (
        <>
          {(total > 4 || searching) && (
            <label className="mb-8 block max-w-sm">
              <span className="sr-only">Search projects</span>
              <SearchInput placeholder="Search by name or URL" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
          )}
          {shown.length === 0 && <p className="quiet">No project matches &ldquo;{search}&rdquo;.</p>}
          <ul className={`border-t border-hairline transition-opacity duration-150 ${placeholder ? "opacity-50" : ""}`}>
            {shown.map((p) => (
              <li key={p.id} className="border-b border-hairline-soft">
                <Link href={`/projects/${p.id}`} className="group grid gap-x-10 gap-y-5 py-8 transition-colors hover:bg-surface-soft/60 sm:px-3 md:grid-cols-[1fr_auto] md:items-center">
                  <div className="min-w-0">
                    <p className="caption mb-3 text-ink-soft">Project {String(p.id).padStart(2, "0")}</p>
                    <div className="flex flex-wrap items-center gap-3">
                      <h2 className="text-[clamp(19px,1.8vw,23px)] leading-[1.1] font-[300] tracking-[-0.035em] wrap-break-word">{p.name}</h2>
                      {p.last_run_status && <Badge value={p.last_run_status} />}
                    </div>
                    <div className="quiet mt-2 truncate">{p.base_url}</div>
                  </div>
                  <dl className="flex gap-9 md:justify-end">
                    {(
                      [
                        ["pages", p.pages],
                        ["tests", p.test_cases],
                        ["runs", p.runs],
                        ["open bugs", p.open_bugs],
                      ] as const
                    ).map(([k, v]) => (
                      <div key={k}>
                        <dd className={`text-[22px] leading-none tracking-[-0.03em] tabular-nums ${k === "open bugs" && v > 0 ? "font-[500]" : "font-[200]"}`}>{v}</dd>
                        <dt className="caption mt-3 text-ink-soft">{k}</dt>
                      </div>
                    ))}
                  </dl>
                </Link>
              </li>
            ))}
          </ul>
          <Pagination total={total} limit={PAGE_SIZE} offset={list.offset} onChange={list.setOffset} noun="projects" busy={placeholder} />
        </>
      )}
    </>
  );
}
