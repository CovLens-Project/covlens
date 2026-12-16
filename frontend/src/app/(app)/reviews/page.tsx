"use client";

import { Suspense } from "react";
import { InboxScreen } from "./InboxScreen";

// useSearchParams in the inbox needs a Suspense boundary for static prerendering.
export default function ReviewsPage() {
  return (
    <Suspense>
      <InboxScreen />
    </Suspense>
  );
}
