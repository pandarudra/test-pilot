"use client";

import { BugsList } from "@/components/BugsList";
import { PageHeader } from "@/components/ui";

export default function BugsPage() {
  return (
    <>
      <PageHeader label="Triage" title="Bugs" lead="Every failed check across all projects, grouped so one problem is one bug." />
      <BugsList />
    </>
  );
}
