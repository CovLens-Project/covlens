"use client";

import { Suspense, use } from "react";
import { DocumentDetailScreen } from "./DocumentDetailScreen";

export default function DocumentDetailPage({ params }: { params: Promise<{ pid: string; did: string }> }) {
  const { pid, did } = use(params);
  // useSearchParams needs a Suspense boundary for static prerendering.
  return (
    <Suspense>
      <DocumentDetailScreen pid={pid} did={did} />
    </Suspense>
  );
}
