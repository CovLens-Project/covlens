"use client";

import { use } from "react";
import { ChecklistScreen } from "./ChecklistScreen";

export default function ChecklistPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  return <ChecklistScreen rid={rid} />;
}
