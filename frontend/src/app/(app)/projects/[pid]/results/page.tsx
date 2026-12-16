"use client";

import { use } from "react";
import { ResultsScreen } from "./ResultsScreen";

export default function Page({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  return <ResultsScreen pid={pid} />;
}
