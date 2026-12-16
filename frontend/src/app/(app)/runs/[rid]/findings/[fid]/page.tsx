"use client";

import { use } from "react";
import { FindingDetailScreen } from "./FindingDetailScreen";

export default function FindingDetailPage({ params }: { params: Promise<{ rid: string; fid: string }> }) {
  const { rid, fid } = use(params);
  return <FindingDetailScreen rid={rid} fid={fid} />;
}
