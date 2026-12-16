"use client";

import { use } from "react";
import { PublicationScreen } from "./PublicationScreen";

export default function PublicationPage({ params }: { params: Promise<{ pubid: string }> }) {
  const { pubid } = use(params);
  return <PublicationScreen pubid={pubid} />;
}
