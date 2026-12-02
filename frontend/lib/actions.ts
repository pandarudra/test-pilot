"use client";

import { api, type Bug, type BugStatus, type Dashboard, type Paged, type Project, type TestCase, type TestCasePage } from "@/lib/api";
import { type Entry, useQueries, useUI } from "@/lib/store";

/**
 * Optimistic mutations: patch every cached view of the entity now, send the request,
 * then reconcile with the server's answer, or roll back and say what failed.
 */
async function optimistic<T>(apply: () => Record<string, Entry>, request: () => Promise<T>, failure: string): Promise<T | undefined> {
  const snapshot = apply();
  try {
    return await request();
  } catch (e) {
    useQueries.getState().restore(snapshot);
    useUI.getState().toast(`${failure}: ${(e as Error).message}`);
    return undefined;
  }
}

const isBugList = (key: string) => key.startsWith("/api/bugs?");
const listStatus = (key: string) => new URLSearchParams(key.split("?")[1]).get("status");

export async function setBugStatus(bug: Bug, status: BugStatus) {
  const q = useQueries.getState();
  const wasOpen = bug.status === "open";
  const nowOpen = status === "open";
  const openDelta = Number(nowOpen) - Number(wasOpen);

  const saved = await optimistic(
    () => ({
      ...q.patch(
        (k) => k === `/api/bugs/${bug.id}`,
        (b) => ({ ...(b as Bug), status }),
      ),
      ...q.patch(isBugList, (data, key) => {
        const page = data as Paged<Bug>;
        if (!page.items.some((b) => b.id === bug.id)) return page;
        const filter = listStatus(key);
        if (filter && filter !== status) {
          // The bug no longer belongs in a list filtered to another status.
          return { ...page, items: page.items.filter((b) => b.id !== bug.id), total: page.total - 1 };
        }
        return { ...page, items: page.items.map((b) => (b.id === bug.id ? { ...b, status } : b)) };
      }),
      ...(openDelta
        ? {
            ...q.patch(
              (k) => k === "/api/dashboard",
              (d) => ({ ...(d as Dashboard), open_bugs: (d as Dashboard).open_bugs + openDelta }),
            ),
            ...q.patch(
              (k) => k === `/api/projects/${bug.project_id}`,
              (p) => ({ ...(p as Project), open_bugs: (p as Project).open_bugs + openDelta }),
            ),
          }
        : {}),
    }),
    () => api<Bug>(`/api/bugs/${bug.id}`, { method: "PATCH", json: { status } }),
    "Could not update the bug",
  );
  if (saved) {
    q.setData<Bug>(`/api/bugs/${bug.id}`, () => saved);
    // Refetch the visible bug pages too: the removed row's slot is refilled by the next bug on the following page.
    q.invalidate("/api/dashboard", "/api/projects", "/api/bugs?");
  }
}

function patchTestCases(projectId: string, changing: TestCase[], enabled: boolean) {
  const ids = new Set(changing.map((t) => t.id));
  const delta = enabled ? changing.length : -changing.length;
  return useQueries.getState().patch(
    (k) => k.startsWith(`/api/projects/${projectId}/test-cases`),
    (data) => {
      const page = data as TestCasePage;
      if (!page.items.some((t) => ids.has(t.id))) return { ...page, enabled_total: page.enabled_total + delta };
      return {
        ...page,
        items: page.items.map((t) => (ids.has(t.id) ? { ...t, enabled } : t)),
        enabled_total: page.enabled_total + delta,
      };
    },
  );
}

export async function setTestCasesEnabled(projectId: string, tests: TestCase[], enabled: boolean) {
  const changing = tests.filter((t) => t.enabled !== enabled);
  if (!changing.length) return;
  await optimistic(
    () => patchTestCases(projectId, changing, enabled),
    // ponytail: one PATCH per test; add a bulk endpoint if people toggle hundreds at once.
    () => Promise.all(changing.map((t) => api<TestCase>(`/api/test-cases/${t.id}`, { method: "PATCH", json: { enabled } }))),
    enabled ? "Could not enable tests" : "Could not disable tests",
  );
}

/** Removes the project from every list immediately; restores it if the server refuses. */
export async function deleteProject(project: Project) {
  const q = useQueries.getState();
  const ok = await optimistic(
    () =>
      q.patch(
        (k) => k === "/api/projects" || k.startsWith("/api/projects?"),
        (data) => {
          const page = data as Paged<Project>;
          if (!page.items.some((p) => p.id === project.id)) return page;
          return { ...page, items: page.items.filter((p) => p.id !== project.id), total: page.total - 1 };
        },
      ),
    () => api(`/api/projects/${project.id}`, { method: "DELETE" }).then(() => true),
    `Could not delete "${project.name}"`,
  );
  if (ok) q.invalidate("/api/dashboard", "/api/runs", "/api/bugs", `/api/projects/${project.id}`);
  return Boolean(ok);
}

/** Answer "what should this do?" on a needs-review item. A stated expectation makes it a real (open) bug. */
export async function answerBug(bug: Bug, expected_behavior: string) {
  const q = useQueries.getState();
  try {
    const saved = await api<Bug>(`/api/bugs/${bug.id}`, { method: "PATCH", json: { expected_behavior } });
    q.setData<Bug>(`/api/bugs/${bug.id}`, () => saved);
    q.invalidate("/api/dashboard", "/api/projects", "/api/bugs?");
    useUI.getState().toast(saved.status === "open" ? "Saved. This is now an open bug." : "Saved.");
  } catch (e) {
    useUI.getState().toast(`Could not save: ${(e as Error).message}`);
  }
}
