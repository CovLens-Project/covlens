"use client";

import { use } from "react";
import { ProgressScreen } from "./ProgressScreen";

export default function RunProgressPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  return <ProgressScreen rid={rid} />;
}
