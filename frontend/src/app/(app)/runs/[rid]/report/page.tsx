"use client";

import { use } from "react";
import { ReportEditScreen } from "./ReportEditScreen";

export default function ReportEditPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  return <ReportEditScreen rid={rid} />;
}
