"use client";

import { Suspense } from "react";
import { ProjectList } from "./ProjectList";

export default function ProjectsPage() {
  // useSearchParams needs a Suspense boundary for static prerendering.
  return (
    <Suspense>
      <ProjectList />
    </Suspense>
  );
}
