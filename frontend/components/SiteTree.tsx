"use client";

import { useEffect } from "react";
import type { SiteNode } from "@/lib/api";
import { useQueries, useQuery } from "@/lib/store";
import { Window, cx } from "@/components/ui";

interface Branch {
  name: string;
  page?: SiteNode;
  children: Map<string, Branch>;
}

/** Root, then /this, then /this/that: pages arranged by their address. */
function grow(nodes: SiteNode[]) {
  const root: Branch = { name: "/", children: new Map() };
  for (const n of nodes) {
    let at = root;
    for (const part of new URL(n.url).pathname.split("/").filter(Boolean)) {
      let next = at.children.get(part);
      if (!next) at.children.set(part, (next = { name: `/${part}`, children: new Map() }));
      at = next;
    }
    at.page ??= n;
  }
  return root;
}

function Leaf({ b }: { b: Branch }) {
  const status = b.page?.http_status ?? 0;
  return (
    <li className="tree-node">
      <span className="flex items-baseline gap-2 py-0.5">
        <span className={cx(!b.page && "text-[#8c8c89]", status >= 400 && "text-[#ff8f86]")}>{b.name}</span>
        {b.page?.signed_in && <span className="rounded-sm bg-white/10 px-1 text-[10px]">signed in</span>}
        {status >= 400 && <span className="text-[10px] text-[#ff8f86]">{status}</span>}
        {b.page?.title && <span className="truncate text-[#8c8c89]">{b.page.title}</span>}
      </span>
      {b.children.size > 0 && <ul className="tree">{[...b.children.values()].map((c) => <Leaf key={c.name} b={c} />)}</ul>}
    </li>
  );
}

/** The site map of an exploration, growing while it runs: each new page slides into its place. */
export function SiteTree({ explorationId, found, running }: { explorationId: number; found: number; running: boolean }) {
  const key = `/api/explorations/${explorationId}/tree`;
  const { data } = useQuery<SiteNode[]>(key, { keepPrevious: true });
  useEffect(() => {
    void useQueries.getState().fetch(key);
  }, [key, found, running]);
  if (!data?.length) return null;
  const root = grow(data);
  return (
    <Window title={`site map · ${data.length} page${data.length === 1 ? "" : "s"}`}>
      <div className="max-h-96 overflow-auto p-4 font-mono text-[12px] leading-[1.6] whitespace-nowrap text-terminal-ink [text-shadow:none]">
        <ul>
          <Leaf b={root} />
        </ul>
      </div>
    </Window>
  );
}
