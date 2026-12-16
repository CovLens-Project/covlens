"use client";

import { Suspense, use } from "react";
import { RuleDetailScreen } from "./RuleDetailScreen";

export default function RuleDetailPage({ params }: { params: Promise<{ pid: string; rvid: string }> }) {
  const { pid, rvid } = use(params);
  return (
    <Suspense>
      <RuleDetailScreen pid={pid} rvid={rvid} />
    </Suspense>
  );
}
