"use client";

import { use } from "react";
import { ProjectOverview } from "./ProjectOverview";

export default function ProjectOverviewPage({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  return <ProjectOverview pid={pid} />;
}
