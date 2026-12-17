import type { DecisionAction, components } from "@covlens/contracts";
import { labelFor } from "../../../../../components/ui/labels";

type DecisionIn = components["schemas"]["DecisionIn"];
type ReviewRequestOut = components["schemas"]["ReviewRequestOut"];

export const t = (key: string) => labelFor("review", key);

export const ACTIONS: readonly DecisionAction[] = ["approve", "revise", "reject", "supplement", "reject_run"];

// D-41 / D-43 review_apply.ALLOWED_DECISIONS: approve covers every kind (for missing_type it confirms
// "no such clause"), revise applies to rules and interpretations, reject to rules, interpretations and
// mappings. missing_type takes only approve and supplement.
const APPROVABLE: readonly ReviewRequestOut["kind"][] = ["rule", "mapping", "interpretation", "version_conflict", "missing_type"];
const REVISABLE: readonly ReviewRequestOut["kind"][] = ["rule", "interpretation"];
const REJECTABLE: readonly ReviewRequestOut["kind"][] = ["rule", "mapping", "interpretation"];

// F-04: with no request waiting, `approve` confirms the verdicts as a whole (no request_id).
export const confirmsRun = (action: DecisionAction, requests: readonly ReviewRequestOut[]): boolean =>
  action === "approve" && requests.every((r) => r.status !== "pending");

export function targetsFor(action: DecisionAction, requests: readonly ReviewRequestOut[]): ReviewRequestOut[] {
  const kinds = action === "approve" ? APPROVABLE : action === "revise" ? REVISABLE : action === "reject" ? REJECTABLE : [];
  return requests.filter((r) => r.status === "pending" && kinds.includes(r.kind));
}

export const REVISION_FIELDS = ["metric", "comparator", "threshold", "period", "consequence", "formula_id"] as const;
export type RevisionField = (typeof REVISION_FIELDS)[number];
export type Revision = Record<RevisionField, string>;
export const EMPTY_REVISION: Revision = { metric: "", comparator: "", threshold: "", period: "", consequence: "", formula_id: "" };

// The RuleRevision payload: only the filled fields (empty ones would be rejected as "empty").
function revisionPayload(rev: Revision): { payload: Record<string, unknown> } | { error: string } {
  const payload: Record<string, unknown> = {};
  for (const f of REVISION_FIELDS) {
    const v = rev[f].trim();
    if (v === "") continue;
    if (f === "threshold") {
      try {
        const parsed: unknown = JSON.parse(v);
        if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) return { error: "threshold_invalid" };
        payload[f] = parsed;
      } catch {
        return { error: "threshold_invalid" };
      }
    } else payload[f] = v;
  }
  return Object.keys(payload).length === 0 ? { error: "revise_required" } : { payload };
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
  // Chosen option per request id (approve may carry several requests in one POST).
  options: Readonly<Record<string, string>>;
  supplements: readonly string[];
  revision?: Revision;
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
  if (confirmsRun(action, requests)) return reason === "" ? { error: "reason_required" } : { decisions: [{ action, reason, payload: {} }] };
  const chosen = requests.filter((r) => form.targets.includes(r.id));
  if (chosen.length === 0) return { error: "target_required" };
  const req = chosen[0]!;
  if (action === "revise") {
    const rev = revisionPayload(form.revision ?? EMPTY_REVISION);
    if ("error" in rev) return rev;
    if (reason === "") return { error: "reason_required" };
    return { decisions: [{ request_id: req.id, action, reason, payload: rev.payload }] };
  }
  const optionOf = (r: ReviewRequestOut) => form.options[r.id] ?? "";
  if (action === "approve" && chosen.some((r) => r.options.length > 0 && !r.options.some((o) => o.value === optionOf(r)))) return { error: "option_required" };
  if (reason === "") return { error: "reason_required" };
  if (action === "approve") return { decisions: chosen.map((r) => ({ request_id: r.id, action, reason, payload: approvePayload(r, optionOf(r)) })) };
  return { decisions: chosen.map((r) => ({ request_id: r.id, action, reason, payload: {} })) };
}

// Pending requests an approve leaves out: the backend routes an approve straight to publishing (review_core.route_for).
export const leftOutCount = (action: DecisionAction, requests: readonly ReviewRequestOut[], chosenIds: readonly string[]): number =>
  action === "approve" ? requests.filter((r) => r.status === "pending" && !chosenIds.includes(r.id)).length : 0;

export type CrossReference = { clause_no: string; written: string; suggested: string; expected: string };

// D-43 (3): the impact carries the findings as `cross_references`; a single flat object is read too.
export function crossReferencesOf(req: ReviewRequestOut): CrossReference[] {
  if (req.why !== "cross_reference_mismatch") return [];
  const impact = req.impact ?? {};
  const text = (v: unknown) => (typeof v === "string" ? v : "");
  const one = (x: unknown): CrossReference => {
    const o = (x ?? {}) as Record<string, unknown>;
    return { clause_no: text(o.clause_no), written: text(o.written), suggested: text(o.suggested), expected: text(o.expected) };
  };
  const list = Array.isArray(impact.cross_references) ? impact.cross_references.map(one) : [one(impact)];
  return list.filter((c) => c.written !== "" || c.suggested !== "" || c.expected !== "");
}
