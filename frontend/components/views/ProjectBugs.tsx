"use client";

import { useParams } from "next/navigation";
import { BugsList } from "@/components/BugsList";

export default function ProjectBugs() {
  const { id } = useParams<{ id: string }>();
  return <BugsList projectId={id} />;
}
