"use client";

import { Suspense, use } from "react";
import { FindingsScreen } from "./FindingsScreen";

export default function FindingsPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  // useSearchParams needs a Suspense boundary for static prerendering.
  return (
    <Suspense>
      <FindingsScreen rid={rid} />
    </Suspense>
  );
}
