"use client";

import { PagedRuns } from "@/components/RunsTable";
import { ButtonLink, Empty, PageHeader } from "@/components/ui";

export default function RunsPage() {
  return (
    <>
      <PageHeader label="Execution" title="Test runs" lead="Every run across all projects, newest first." />
      <PagedRuns
        base="/api/runs"
        showProject
        empty={
          <Empty title="No test runs yet" action={<ButtonLink href="/projects">Go to projects</ButtonLink>}>
            Open a project, explore it, generate tests, then run them.
          </Empty>
        }
      />
    </>
  );
}
