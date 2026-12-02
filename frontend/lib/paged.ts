"use client";

import { useEffect, useState } from "react";
import type { Paged } from "@/lib/api";
import { useQueries, useQuery } from "@/lib/store";

type Params = Record<string, string | number | boolean | null | undefined>;

export function pagedPath(base: string, params: Params, limit: number, offset: number) {
  const qs = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  return `${base}?${qs}`;
}

/**
 * One paged, filterable list. Changing any filter returns to page 1; the offset is clamped when rows
 * disappear (a deleted last item must not strand you on an empty page); the next page is fetched
 * in the background so "Next" feels instant.
 */
export function usePaged<T, P = Paged<T>>(base: string | null, params: Params, limit: number) {
  const filterKey = JSON.stringify(params);
  const [at, setAt] = useState({ key: filterKey, offset: 0 });
  const [lastTotal, setLastTotal] = useState(0);

  const requested = at.key === filterKey ? at.offset : 0; // a filter changed: back to page 1, no effect needed
  const lastOffset = Math.max(0, Math.ceil(lastTotal / limit) - 1) * limit;
  const offset = Math.min(requested, lastOffset);
  const path = base ? pagedPath(base, params, limit, offset) : null;

  const query = useQuery<P>(path, { keepPrevious: true });
  const page = query.data as unknown as Paged<T> | undefined;
  if (page && page.total !== lastTotal) setLastTotal(page.total);

  const nextOffset = page && !query.placeholder && offset + limit < page.total ? offset + limit : null;
  useEffect(() => {
    if (base && nextOffset !== null) void useQueries.getState().fetch(pagedPath(base, params, limit, nextOffset));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `params` is tracked through filterKey
  }, [base, filterKey, limit, nextOffset]);

  return {
    ...query,
    page,
    items: page?.items ?? [],
    total: page?.total ?? 0,
    offset,
    limit,
    setOffset: (next: number) => setAt({ key: filterKey, offset: Math.max(0, next) }),
  };
}
