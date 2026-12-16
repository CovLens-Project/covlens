"use client";
import { Suspense } from "react";

import { Dashboard } from "./_dashboard/Dashboard";

// useSearchParams in the dashboard needs a Suspense boundary for static prerendering.
export default function Home() {
  return (
    <Suspense>
      <Dashboard />
    </Suspense>
  );
}
