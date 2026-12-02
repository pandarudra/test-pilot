"use client";

import { useParams } from "next/navigation";
import { PagedRuns } from "@/components/RunsTable";
import { Empty } from "@/components/ui";

export default function ProjectRuns() {
  const { id } = useParams<{ id: string }>();
  return <PagedRuns base={`/api/projects/${id}/runs`} reports empty={<Empty title="No test runs yet">Run the tests from the Overview tab.</Empty>} />;
}
