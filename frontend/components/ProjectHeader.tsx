"use client";

import { Trash2 } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import type { Project } from "@/lib/api";
import { deleteProject } from "@/lib/actions";
import { useQuery } from "@/lib/store";
import { Button, ErrorState, PageHeader, TextLink, cx } from "@/components/ui";

export function ProjectHeader() {
  const { id } = useParams<{ id: string }>();
  const path = usePathname();
  const router = useRouter();
  const { data, error, reload } = useQuery<Project>(`/api/projects/${id}`);
  const base = `/projects/${id}`;
  const tabs = [
    { href: base, label: "Overview" },
    { href: `${base}/pages`, label: "Pages", count: data?.pages },
    { href: `${base}/tests`, label: "Test cases", count: data?.test_cases },
    { href: `${base}/runs`, label: "Runs", count: data?.runs },
    { href: `${base}/bugs`, label: "Bugs", count: data?.open_bugs },
    { href: `${base}/analytics`, label: "Analytics" },
    { href: `${base}/login`, label: "Login" },
  ];

  async function remove() {
    if (!data || !confirm(`Delete "${data.name}" and all of its pages, tests, runs and bugs?`)) return;
    // Optimistic: leave now, the project is already gone from the list; it comes back if the delete fails.
    router.push("/projects");
    await deleteProject(data);
  }

  if (error) return <div className="mb-10"><ErrorState message={error} onRetry={reload} /></div>;
  return (
    <>
      <PageHeader
        kicker={<TextLink href="/projects">Projects</TextLink>}
        title={data?.name ?? "…"}
        lead={
          data && (
            <a href={data.base_url} target="_blank" rel="noreferrer" className="break-all underline decoration-hairline underline-offset-4 hover:decoration-ink">
              {data.base_url}
            </a>
          )
        }
      >
        <Button variant="danger" onClick={remove} disabled={!data}><Trash2 className="size-4" strokeWidth={1.8} aria-hidden />Delete project</Button>
      </PageHeader>
      <nav aria-label="Project sections" className="-mt-2 mb-14 overflow-x-auto">
        <ul className="flex min-w-max gap-x-8">
          {tabs.map((t) => {
            const active = t.href === base ? path === base : path.startsWith(t.href);
            return (
              <li key={t.href} className="min-w-20 flex-1 sm:flex-none">
                <Link href={t.href} aria-current={active ? "page" : undefined} className="group block pb-1">
                  <span className={cx("mb-3 block h-px transition-[width,background-color] duration-500 ease-out", active ? "w-full bg-ink" : "w-8 bg-hairline group-hover:w-14 group-hover:bg-ink-soft")} />
                  <span className={cx("flex items-baseline gap-2 text-[14px] whitespace-nowrap transition-colors", active ? "font-[500]" : "text-ink-soft group-hover:text-ink")}>
                    {t.label}
                    {t.count !== undefined && <span className="font-mono text-[11px] tabular-nums text-ink-soft">{t.count}</span>}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </>
  );
}
