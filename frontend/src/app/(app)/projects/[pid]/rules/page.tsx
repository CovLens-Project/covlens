"use client";

import { Suspense, use } from "react";
import { RulesScreen } from "./RulesScreen";

export default function RulesPage({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  // useSearchParams needs a Suspense boundary for static prerendering.
  return (
    <Suspense>
      <RulesScreen pid={pid} />
    </Suspense>
  );
}
