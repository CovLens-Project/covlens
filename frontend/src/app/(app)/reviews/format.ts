import type { components } from "@covlens/contracts";
import { labelFor } from "../../../components/ui/labels";

type FollowUpRow = components["schemas"]["FollowUpRow"];

export const t = (key: string) => labelFor("inbox", key);

// Wireframe v3 fuSt: done, past due, or open. The server owns "overdue" so every screen agrees on today.
export type InboxState = "open" | "overdue" | "done";
export const stateOf = (f: FollowUpRow): InboxState => (f.status === "done" ? "done" : f.overdue ? "overdue" : "open");
export const TONE: Record<InboxState, string | undefined> = { done: "ok", overdue: "warn", open: undefined };
