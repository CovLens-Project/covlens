"use client";

import { use } from "react";
import { HistoryScreen } from "./HistoryScreen";

export default function Page({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  return <HistoryScreen pid={pid} />;
}
