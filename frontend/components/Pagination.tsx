"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { cx } from "@/components/ui";

const step =
  "grid size-10 place-items-center rounded-full ring-1 ring-inset ring-hairline transition-[background-color,box-shadow,transform] duration-150 hover:bg-surface-soft hover:ring-ink-soft active:scale-[0.95] disabled:pointer-events-none disabled:opacity-40";

/** Range, page number and previous/next. Renders nothing when everything fits on one page. */
export function Pagination({
  total,
  limit,
  offset,
  onChange,
  noun = "results",
  busy = false,
  className,
}: {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
  noun?: string;
  busy?: boolean;
  className?: string;
}) {
  if (total <= limit) return null;
  const pages = Math.ceil(total / limit);
  const page = Math.floor(offset / limit) + 1;
  const first = offset + 1;
  const last = Math.min(offset + limit, total);

  return (
    <nav aria-label="Pagination" className={cx("mt-6 flex flex-wrap items-center justify-between gap-3", className)}>
      <p className="text-[13px] tabular-nums" aria-live="polite">
        {first}–{last} of {total} {noun}
      </p>
      <div className="flex items-center gap-3">
        <span className="text-[13px] tabular-nums text-ink-soft">
          Page {page} of {pages}
        </span>
        <button className={step} aria-label="Previous page" disabled={offset === 0 || busy} onClick={() => onChange(offset - limit)}>
          <ChevronLeft className="size-4" strokeWidth={1.8} aria-hidden />
        </button>
        <button className={step} aria-label="Next page" disabled={page >= pages || busy} onClick={() => onChange(offset + limit)}>
          <ChevronRight className="size-4" strokeWidth={1.8} aria-hidden />
        </button>
      </div>
    </nav>
  );
}
