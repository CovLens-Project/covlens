"use client";

import { Suspense } from "react";
import { ReportsScreen } from "./ReportsScreen";

// useSearchParams needs a Suspense boundary for static prerendering.
export default function ReportsPage() {
  return (
    <Suspense>
      <ReportsScreen />
    </Suspense>
  );
}
