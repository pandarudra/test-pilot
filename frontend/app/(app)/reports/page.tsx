"use client";

import { PagedRuns } from "@/components/RunsTable";
import { Empty, PageHeader } from "@/components/ui";

export default function ReportsPage() {
  return (
    <>
      <PageHeader
        label="Share"
        title="Reports"
        lead="A report covers one run: the summary, every test result, and each bug with its screenshot, steps to reproduce and AI analysis. Share it as a single HTML file or a PDF."
      />
      <PagedRuns
        base="/api/runs"
        params={{ finished: true }}
        reports
        showProject
        empty={<Empty title="No finished runs yet">A report becomes available when a test run completes.</Empty>}
      />
    </>
  );
}
