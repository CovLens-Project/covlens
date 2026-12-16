"use client";

import { use } from "react";
import { DecisionScreen } from "../DecisionScreen";

export default function DecisionPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  return <DecisionScreen rid={rid} />;
}
