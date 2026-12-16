"use client";

import { use } from "react";
import { AuditScreen } from "./AuditScreen";

export default function AuditPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  return <AuditScreen rid={rid} />;
}
