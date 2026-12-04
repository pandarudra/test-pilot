"use client";

import type { Tally } from "@/lib/api";
import { cx } from "@/components/ui";

/*
 * Blue / red / amber pass the colour-blind separation check on both themes (green and red do not). "Not run" is a
 * neutral track. Every chart also carries a legend and numbers, so nothing depends on colour alone.
 */
export const SERIES = [
  { key: "passed", label: "Passed", color: "#2a78d6", of: (t: Counts) => t.passed },
  { key: "failed", label: "Failed", color: "#d03b3b", of: (t: Counts) => t.failed },
  { key: "attention", label: "Flaky, questions, errors", color: "#c98500", of: (t: Counts) => t.flaky + t.needs_review + t.error },
  { key: "idle", label: "Not run or skipped", color: "var(--hairline)", of: (t: Counts) => t.not_run + t.skipped },
] as const;

type Counts = Pick<Tally, "passed" | "failed" | "flaky" | "needs_review" | "error" | "not_run" | "skipped">;

export function Legend() {
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-2 text-[12px]">
      {SERIES.map((s) => (
        <li key={s.key} className="flex items-center gap-2">
          <span className="size-2.5 rounded-[3px]" style={{ background: s.color }} aria-hidden />
          {s.label}
        </li>
      ))}
    </ul>
  );
}

/** One horizontal stacked bar per row; bar length is the number of test cases. */
export function StackedRows({ rows }: { rows: (Counts & { name: string; cases: number })[] }) {
  const max = Math.max(1, ...rows.map((r) => r.cases));
  return (
    <ul className="space-y-3">
      {rows.map((r) => {
        const summary = SERIES.map((s) => `${s.label}: ${s.of(r)}`).join(", ");
        return (
          <li key={r.name} className="grid grid-cols-[minmax(0,8rem)_1fr_2.5rem] items-center gap-3 text-[13px] sm:grid-cols-[minmax(0,12rem)_1fr_3rem]">
            <span className="truncate" title={r.name}>{r.name.replaceAll("_", " ")}</span>
            <span className="flex h-4 gap-[2px]" style={{ width: `${(r.cases / max) * 100}%` }} role="img" aria-label={`${r.name}: ${summary}`}>
              {SERIES.map((s) => s.of(r) > 0 && (
                <span key={s.key} className="min-w-[3px] transition-opacity first:rounded-l-[4px] last:rounded-r-[4px] hover:opacity-75" style={{ flexGrow: s.of(r), flexBasis: 0, background: s.color }} title={`${r.name}: ${s.of(r)} ${s.label.toLowerCase()}`} />
              ))}
            </span>
            <span className="text-right font-mono text-[11px] tabular-nums text-ink-soft">{r.cases}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** One column per run, oldest first. */
export function RunColumns({ runs }: { runs: (Counts & { id: number; cases: number })[] }) {
  const max = Math.max(1, ...runs.map((r) => r.cases));
  return (
    <div className="flex h-48 items-end gap-3 overflow-x-auto border-b border-hairline">
      {runs.map((r) => (
        <a key={r.id} href={`/runs/${r.id}`} className="flex h-full min-w-10 flex-1 flex-col items-center justify-end gap-1.5 text-[11px] sm:max-w-16" aria-label={`Run ${r.id}: ${SERIES.map((s) => `${s.label} ${s.of(r)}`).join(", ")}`}>
          <span className="font-mono tabular-nums text-ink-soft">{r.passed}/{r.cases}</span>
          <span className="flex w-6 flex-col-reverse gap-[2px]" style={{ height: `${(r.cases / max) * 70}%` }}>
            {SERIES.map((s) => s.of(r) > 0 && (
              <span key={s.key} className={cx("min-h-[3px] w-full last:rounded-t-[4px]")} style={{ flexGrow: s.of(r), flexBasis: 0, background: s.color }} title={`Run ${r.id}: ${s.of(r)} ${s.label.toLowerCase()}`} />
            ))}
          </span>
          <span className="pb-1.5">Run {r.id}</span>
        </a>
      ))}
    </div>
  );
}

/** Single-series magnitude bars: one hue, value written beside each. */
export function Bars({ rows }: { rows: { name: string; value: number }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.name} className="grid grid-cols-[6rem_1fr_2.5rem] items-center gap-3 text-[13px] capitalize">
          <span>{r.name}</span>
          <span className="h-4 rounded-r-[4px] bg-ink-soft" style={{ width: `${(r.value / max) * 100}%` }} aria-hidden />
          <span className="text-right font-mono text-[11px] tabular-nums">{r.value}</span>
        </li>
      ))}
    </ul>
  );
}
