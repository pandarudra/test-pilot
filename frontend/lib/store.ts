"use client";

import { useEffect, useRef, useState } from "react";
import { create } from "zustand";
import { api, API_URL, type Job } from "@/lib/api";

/**
 * Server state, keyed by API path. Pages read through useQuery (cached, revalidated on
 * mount); mutations patch the cache optimistically and roll back on failure (lib/actions.ts).
 */
export interface Entry {
  data?: unknown;
  error?: string;
  status: "loading" | "success" | "error";
}

interface QueryState {
  queries: Record<string, Entry>;
  subscribers: Record<string, number>;
  fetch: (path: string) => Promise<void>;
  setData: <T>(path: string, update: (prev: T | undefined) => T) => void;
  /** Apply `fn` to every cached entry whose key matches; returns the previous entries for rollback. */
  patch: (match: (key: string) => boolean, fn: (data: unknown, key: string) => unknown) => Record<string, Entry>;
  restore: (snapshot: Record<string, Entry>) => void;
  /** Forget everything (on sign-out, so the next person never sees cached data). */
  clear: () => void;
  /** Refetch matching queries that are on screen; drop the rest so they load fresh next time. */
  invalidate: (...prefixes: string[]) => void;
  subscribe: (path: string) => () => void;
}

const inflight = new Map<string, Promise<void>>();

export const useQueries = create<QueryState>()((set, get) => ({
  queries: {},
  subscribers: {},

  fetch(path) {
    const running = inflight.get(path);
    if (running) return running;
    set((s) => ({ queries: { ...s.queries, [path]: { ...s.queries[path], status: s.queries[path]?.data === undefined ? "loading" : "success" } } }));
    const p = api(path)
      .then((data) => set((s) => ({ queries: { ...s.queries, [path]: { data, status: "success" } } })))
      .catch((e: Error) => set((s) => ({ queries: { ...s.queries, [path]: { ...s.queries[path], error: e.message, status: "error" } } })))
      .finally(() => inflight.delete(path));
    inflight.set(path, p);
    return p;
  },

  setData(path, update) {
    set((s) => ({
      queries: { ...s.queries, [path]: { ...s.queries[path], status: "success", error: undefined, data: update(s.queries[path]?.data as never) } },
    }));
  },

  patch(match, fn) {
    const prev: Record<string, Entry> = {};
    set((s) => {
      const next = { ...s.queries };
      for (const [key, entry] of Object.entries(s.queries)) {
        if (entry.data === undefined || !match(key)) continue;
        const data = fn(entry.data, key);
        if (data !== entry.data) {
          prev[key] = entry;
          next[key] = { ...entry, data };
        }
      }
      return { queries: next };
    });
    return prev;
  },

  clear() {
    inflight.clear();
    set({ queries: {} });
  },

  restore(snapshot) {
    set((s) => ({ queries: { ...s.queries, ...snapshot } }));
  },

  invalidate(...prefixes) {
    const { queries, subscribers } = get();
    const hit = Object.keys(queries).filter((k) => prefixes.some((p) => k.startsWith(p)));
    const dropped = hit.filter((k) => !subscribers[k]);
    if (dropped.length) {
      set((s) => {
        const next = { ...s.queries };
        for (const k of dropped) delete next[k];
        return { queries: next };
      });
    }
    for (const k of hit) if (subscribers[k]) void get().fetch(k);
  },

  subscribe(path) {
    set((s) => ({ subscribers: { ...s.subscribers, [path]: (s.subscribers[path] ?? 0) + 1 } }));
    return () => set((s) => ({ subscribers: { ...s.subscribers, [path]: (s.subscribers[path] ?? 1) - 1 } }));
  },
}));

/** Cached read. Shows cached data immediately and revalidates in the background. `path = null` skips. */
export function useQuery<T>(path: string | null, options: { keepPrevious?: boolean } = {}) {
  const entry = useQueries((s) => (path ? s.queries[path] : undefined));
  // Paged lists: keep showing the last page (dimmed by the caller) while the next one loads, instead of a skeleton.
  const [previous, setPrevious] = useState<unknown>(undefined);
  if (options.keepPrevious && entry?.data !== undefined && entry.data !== previous) setPrevious(entry.data);
  const fetchPath = useQueries((s) => s.fetch);
  const subscribe = useQueries((s) => s.subscribe);

  useEffect(() => {
    if (!path) return;
    const unsubscribe = subscribe(path);
    void fetchPath(path);
    return unsubscribe;
  }, [path, fetchPath, subscribe]);

  const showing = entry?.data !== undefined ? entry.data : options.keepPrevious ? previous : undefined;
  return {
    data: showing as T | undefined,
    /** True while `data` is the previous page and the requested one is still on its way. */
    placeholder: options.keepPrevious === true && entry?.data === undefined && previous !== undefined && entry?.status !== "error",
    error: entry?.status === "error" ? entry.error : undefined,
    loading: path !== null && showing === undefined && entry?.status !== "error",
    reload: () => (path ? fetchPath(path) : Promise.resolve()),
  };
}

/**
 * Live job updates over Server-Sent Events, written into the cached `/api/<kind>/<id>` entry
 * (merged, so a run's executions survive). When the job finishes, dependent views refetch.
 */
export function useJobStream(kind: "runs" | "explorations", id: number | null, onDone?: () => void) {
  const done = useRef(onDone);
  useEffect(() => {
    done.current = onDone;
  });

  useEffect(() => {
    if (id === null) return;
    const q = useQueries.getState();
    const key = `/api/${kind}/${id}`;
    const es = new EventSource(API_URL + key + "/events");
    es.onmessage = (e) => q.setData<Job>(key, (prev) => ({ ...prev, ...JSON.parse(e.data) }));
    es.addEventListener("done", () => {
      es.close();
      q.invalidate(key, "/api/projects", "/api/dashboard", "/api/runs", "/api/bugs");
      done.current?.();
    });
    es.onerror = () => es.close();
    return () => es.close();
  }, [kind, id]);
}

// ---------- UI state ----------

export interface Toast {
  id: number;
  message: string;
  tone: "error" | "info";
}

interface UIState {
  navOpen: boolean;
  setNavOpen: (open: boolean) => void;
  /** Desktop sidebar as an icon rail. Mirrors <html data-nav>, which the inline script sets before paint. */
  navCollapsed: boolean;
  setNavCollapsed: (collapsed: boolean) => void;
  toasts: Toast[];
  toast: (message: string, tone?: Toast["tone"]) => void;
  dismiss: (id: number) => void;
}

let toastId = 0;

export const useUI = create<UIState>()((set, get) => ({
  navOpen: false,
  setNavOpen: (navOpen) => set({ navOpen }),
  navCollapsed: false,
  setNavCollapsed(collapsed) {
    try {
      localStorage.setItem("tp-nav", collapsed ? "collapsed" : "open");
    } catch {
      /* private mode: applies for this session only */
    }
    if (collapsed) document.documentElement.dataset.nav = "collapsed";
    else delete document.documentElement.dataset.nav;
    set({ navCollapsed: collapsed });
  },
  toasts: [],
  toast(message, tone = "error") {
    const id = ++toastId;
    set((s) => ({ toasts: [...s.toasts.slice(-2), { id, message, tone }] }));
    setTimeout(() => get().dismiss(id), 6000);
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));
