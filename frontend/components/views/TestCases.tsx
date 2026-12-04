"use client";

import { Play, ToggleLeft, ToggleRight } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { ExportButtons, PlaywrightCode } from "@/components/Exports";
import { Pagination } from "@/components/Pagination";
import { api, type Run, type TestCase, type TestCasePage, type TestStep } from "@/lib/api";
import { setTestCasesEnabled } from "@/lib/actions";
import { useDebounced } from "@/lib/hooks";
import { pagedPath, usePaged } from "@/lib/paged";
import { useUI } from "@/lib/store";
import { Badge, Button, Empty, ErrorState, Loading, Notice, inputCls, SearchInput } from "@/components/ui";

const PAGE_SIZE = 25;

export function stepText(s: TestStep) {
  const target = s.selector ? ` ${s.selector}` : s.url ? ` ${s.url}` : "";
  const extra = s.value !== undefined ? ` = ${JSON.stringify(s.value)}` : s.text ? ` "${s.text}"` : s.key ? ` ${s.key}` : s.width ? ` ${s.width}×${s.height}` : s.state ? ` is ${s.state}` : "";
  return `${s.action}${s.match ? ` ${s.match}` : ""}${target}${extra}`;
}

export default function TestCases() {
  const { id } = useParams<{ id: string }>();
  const projectId = id; // a UUID string
  const router = useRouter();
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const search = useDebounced(q.trim());
  const filters = { search, category };
  const list = usePaged<TestCase, TestCasePage>(`/api/projects/${id}/test-cases`, filters, PAGE_SIZE);
  const { error, loading, reload, items: shown, total, placeholder } = list;
  const data = list.page as TestCasePage | undefined;
  const [open, setOpen] = useState<number | null>(null);
  // Selection belongs to the page you are looking at: moving to another page or filter starts fresh.
  const here = pagedPath("", filters, PAGE_SIZE, list.offset);
  const [sel, setSel] = useState<{ key: string; ids: Set<number> }>({ key: here, ids: new Set() });
  const selected = sel.key === here ? sel.ids : new Set<number>();
  const [starting, setStarting] = useState(false);
  const filtering = search !== "" || category !== "";

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (loading) return <Loading />;
  if (!data || (data.total === 0 && !filtering)) return <Empty title="No test cases yet">Generate them from the Overview tab after exploring.</Empty>;

  const picked = shown.filter((t) => selected.has(t.id));
  const pick = (tid: number) => {
    const ids = new Set(selected);
    if (ids.has(tid)) ids.delete(tid);
    else ids.add(tid);
    setSel({ key: here, ids });
  };
  const allShownPicked = shown.length > 0 && shown.every((t) => selected.has(t.id));

  async function runSelected() {
    setStarting(true);
    try {
      const r = await api<Run>(`/api/projects/${id}/runs`, { method: "POST", json: { test_case_ids: [...selected] } });
      router.push(`/runs/${r.id}`);
    } catch (e) {
      useUI.getState().toast((e as Error).message);
      setStarting(false);
    }
  }

  return (
    <>
      <div className="mb-6 flex flex-wrap items-center gap-3">
        <label className="w-full max-w-xs">
          <span className="sr-only">Search tests</span>
          <SearchInput placeholder="Search tests" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <label>
          <span className="sr-only">Category</span>
          <select className={inputCls} value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {data.categories.map((c) => <option key={c} value={c}>{c.replace("_", " ")}</option>)}
          </select>
        </label>
        <p className="text-[14px]">
          <span className="font-[540] tabular-nums">{data.enabled_total}</span> enabled
          {filtering && <span className="text-ink-soft"> · {total} match</span>}
        </p>
        <span className="flex flex-wrap gap-2 sm:ml-auto"><ExportButtons base={`/api/projects/${id}`} /></span>
      </div>

      {selected.size > 0 && (
        <div className="sticky top-16 z-10 mb-4 flex flex-wrap items-center gap-2 rounded-full bg-ink py-1.5 pr-1.5 pl-5 text-canvas lg:top-4">
          <span className="mr-auto text-[14px] font-[480]">{selected.size} selected on this page</span>
          <Button variant="ghost" className="text-canvas hover:bg-canvas/15" onClick={() => setTestCasesEnabled(projectId, picked, true)}><ToggleRight className="size-4" strokeWidth={1.8} aria-hidden />Enable</Button>
          <Button variant="ghost" className="text-canvas hover:bg-canvas/15" onClick={() => setTestCasesEnabled(projectId, picked, false)}><ToggleLeft className="size-4" strokeWidth={1.8} aria-hidden />Disable</Button>
          <Button variant="secondary" onClick={runSelected} disabled={starting}><Play className="size-4" strokeWidth={1.8} aria-hidden />{starting ? "Starting…" : "Run selected"}</Button>
        </div>
      )}

      <div className={`border-t border-hairline transition-opacity duration-150 ${placeholder ? "opacity-50" : ""}`}>
        <label className="flex items-center gap-3 border-b border-hairline px-1 py-4">
          <input
            type="checkbox"
            className="size-5 accent-signal"
            checked={allShownPicked}
            onChange={() => setSel({ key: here, ids: allShownPicked ? new Set() : new Set(shown.map((t) => t.id)) })}
          />
          <span className="caption text-ink-soft">Select this page</span>
        </label>
        <ul className="divide-y divide-hairline-soft">
          {shown.map((t) => (
            <li key={t.id} className="px-1 py-4">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <input type="checkbox" aria-label={`Select ${t.key}`} className="size-5 accent-signal" checked={selected.has(t.id)} onChange={() => pick(t.id)} />
                <button className="min-w-0 flex-1 text-left" onClick={() => setOpen(open === t.id ? null : t.id)} aria-expanded={open === t.id}>
                  <span className="caption mr-2 align-middle">{t.key}</span>
                  <span className={t.enabled ? "font-[480]" : "font-[320] line-through decoration-1"}>{t.title}</span>
                </button>
                <span className="flex flex-wrap items-center gap-1.5">
                  <Badge value={t.category} />
                  <Badge value={t.priority} />
                  {t.source === "ai" && <Badge value="ai" />}
                  {t.last_status && <Badge value={t.last_status} />}
                </span>
                <Toggle checked={t.enabled} label={`${t.enabled ? "Disable" : "Enable"} ${t.key}`} onChange={() => setTestCasesEnabled(projectId, [t], !t.enabled)} />
              </div>
              {open === t.id && (
                <div className="mt-4 space-y-3 pb-1 text-[14px] sm:pl-8">
                  {t.description && <p>{t.description}</p>}
                  {t.preconditions.map((p) => <Notice key={p}>{p}</Notice>)}
                  <ol className="list-decimal space-y-1.5 pl-5">
                    {t.steps.map((s, i) => (
                      <li key={i}>
                        {s.description || s.action} <code className="ml-1 font-mono text-[11px] break-all">{stepText(s)}</code>
                      </li>
                    ))}
                  </ol>
                  <p><span className="font-[540]">Expected:</span> {t.expected_result}</p>
                  <p className="quiet">Starts at {t.start_url}. Needs: {t.required_capabilities.join(", ")}.</p>
                  <PlaywrightCode testCaseId={t.id} />
                </div>
              )}
            </li>
          ))}
        </ul>
      </div>
      {shown.length === 0 && <p className="quiet mt-6">No test matches these filters.</p>}
      <Pagination total={total} limit={PAGE_SIZE} offset={list.offset} onChange={list.setOffset} noun="tests" busy={placeholder} />
    </>
  );
}

/** Switch that flips instantly (optimistic); the store rolls it back if the server refuses. */
function Toggle({ checked, label, onChange }: { checked: boolean; label: string; onChange: () => void }) {
  return (
    <button
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={onChange}
      className="relative inline-flex h-7 w-12 shrink-0 items-center rounded-full p-1 transition-colors duration-150 aria-checked:bg-ink bg-hairline"
    >
      <span className={`size-5 rounded-full bg-canvas transition-transform duration-150 ${checked ? "translate-x-5" : "translate-x-0"}`} />
    </button>
  );
}
