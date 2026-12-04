"use client";

import { BugsList } from "@/components/BugsList";
import { PageHeader } from "@/components/ui";

export default function BugsPage() {
  return (
    <>
      <PageHeader label="Triage" title="Bugs" lead="Failed checks from all projects, with each underlying problem listed as one bug." />
      <BugsList />
    </>
  );
}
