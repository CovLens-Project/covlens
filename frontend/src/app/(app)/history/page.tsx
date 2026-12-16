"use client";

import { Suspense } from "react";
import { HistoryScreen } from "./HistoryScreen";

// useSearchParams needs a Suspense boundary for static prerendering.
export default function HistoryPage() {
  return (
    <Suspense>
      <HistoryScreen />
    </Suspense>
  );
}
