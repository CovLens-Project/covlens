"use client";

import { Suspense, use } from "react";
import { ActualsScreen } from "./ActualsScreen";

export default function Page({ params }: { params: Promise<{ pid: string }> }) {
  const { pid } = use(params);
  return (
    <Suspense>
      <ActualsScreen pid={pid} />
    </Suspense>
  );
}
