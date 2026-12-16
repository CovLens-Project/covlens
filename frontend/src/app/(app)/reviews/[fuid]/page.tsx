"use client";

import { use } from "react";
import { FollowUpScreen } from "../FollowUpScreen";

export default function FollowUpPage({ params }: { params: Promise<{ fuid: string }> }) {
  const { fuid } = use(params);
  return <FollowUpScreen fuid={fuid} />;
}
