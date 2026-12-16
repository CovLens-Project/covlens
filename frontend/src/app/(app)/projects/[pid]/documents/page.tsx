"use client";

import { Suspense, use } from "react";
import { DocumentsScreen } from "./DocumentsScreen";

export default function DocumentsPage({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  // useSearchParams needs a Suspense boundary for static prerendering.
  return (
    <Suspense>
      <DocumentsScreen pid={pid} />
    </Suspense>
  );
}
