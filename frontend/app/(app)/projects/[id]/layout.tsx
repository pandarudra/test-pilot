import { Suspense } from "react";
import { ProjectHeader } from "@/components/ProjectHeader";

export default function ProjectLayout({ children }: LayoutProps<"/projects/[id]">) {
  return (
    <>
      <Suspense fallback={<div className="mb-8 h-24 animate-pulse rounded-3xl bg-surface-soft" />}>
        <ProjectHeader />
      </Suspense>
      {children}
    </>
  );
}
