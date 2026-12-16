import type { DecisionAction, components } from "@covlens/contracts";
import { labelFor } from "../../../../../components/ui/labels";

type DecisionIn = components["schemas"]["DecisionIn"];
type ReviewRequestOut = components["schemas"]["ReviewRequestOut"];

export const t = (key: string) => labelFor("review", key);

export const ACTIONS: readonly DecisionAction[] = ["approve", "revise", "reject", "supplement", "reject_run"];

// 05 §2.5: revise and reject apply to rules and mappings only.
const RULE_KINDS: readonly ReviewRequestOut["kind"][] = ["rule", "mapping"];

export function targetsFor(action: DecisionAction, requests: readonly ReviewRequestOut[]): ReviewRequestOut[] {
  if (action === "approve") return [...requests];
  if (action === "revise" || action === "reject") return requests.filter((r) => RULE_KINDS.includes(r.kind));
  return [];
}

// Approving an interpretation or a version conflict carries the chosen option as payload (05 §2.5).
function approvePayload(req: ReviewRequestOut, option: string): Record<string, unknown> {
  if (req.kind === "interpretation") return { interpretation: option };
  if (req.kind === "version_conflict") return { document_version_id: option };
  return option === "" ? {} : { value: option };
}

export type DecisionForm = {
  action: DecisionAction;
  reason: string;
  targets: readonly string[];
  option: string;
  supplements: readonly string[];
};

// Returns the missing-input message key, or the decisions to send.
export function buildDecisions(form: DecisionForm, requests: readonly ReviewRequestOut[]): { error: string } | { decisions: DecisionIn[] } {
  const reason = form.reason.trim();
  const { action } = form;
  // Selections are checked before the reason so the hint names the first thing still missing, top to bottom.
  if (action === "reject_run") return reason === "" ? { error: "reason_required" } : { decisions: [{ action, reason, payload: {} }] };
  if (action === "supplement") {
    if (form.supplements.length === 0) return { error: "supplement_required" };
    if (reason === "") return { error: "reason_required" };
    return { decisions: [{ action, reason, payload: { requested_items: [...form.supplements] } }] };
  }
  const chosen = requests.filter((r) => form.targets.includes(r.id));
  if (chosen.length === 0) return { error: "target_required" };
  const req = chosen[0]!;
  if (action === "approve" && req.options.length > 0 && !req.options.some((o) => o.value === form.option)) return { error: "option_required" };
  if (reason === "") return { error: "reason_required" };
  if (action === "approve") return { decisions: [{ request_id: req.id, action, reason, payload: approvePayload(req, form.option) }] };
  return { decisions: chosen.map((r) => ({ request_id: r.id, action, reason, payload: {} })) };
}
