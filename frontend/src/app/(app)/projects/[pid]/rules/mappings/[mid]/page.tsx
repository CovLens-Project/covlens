"use client";

import { Suspense, use } from "react";
import { MappingDetailScreen } from "./MappingDetailScreen";

export default function MappingDetailPage({ params }: { params: Promise<{ pid: string; mid: string }> }) {
  const { pid, mid } = use(params);
  return (
    <Suspense>
      <MappingDetailScreen pid={pid} mid={mid} />
    </Suspense>
  );
}
