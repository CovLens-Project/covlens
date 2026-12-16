"use client";

import { Suspense } from "react";
import { IntakeScreen } from "./IntakeScreen";

export default function NewRunPage() {
  // useSearchParams needs a Suspense boundary for static prerendering.
  return (
    <Suspense>
      <IntakeScreen />
    </Suspense>
  );
}
