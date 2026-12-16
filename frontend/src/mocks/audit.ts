import type { components } from "@covlens/contracts";
import { RID_R1, RID_R2 } from "./findings";
import { decisionsOf, draftVersionsOf, publishOf } from "./review";
import { peekRun } from "./runs";

type AuditResponse = components["schemas"]["AuditResponse"];
type AuditEvent = components["schemas"]["AuditEvent"];
type RunDetail = components["schemas"]["RunDetail"];

const REVIEWER = "user:00000000-0000-4000-8000-000000000002";

// Events the screens above caused, in order, on top of the two fixed ones every run has.
function eventsOf(run: RunDetail): AuditEvent[] {
  const out: AuditEvent[] = [
    { at: "2030-07-01T09:00:00Z", actor: "agent", event: "draft_created", target: null, data: {} },
    { at: "2030-07-01T09:30:00Z", actor: REVIEWER, event: "checklist_checked", target: null, data: {} },
  ];
  const decisions = decisionsOf(run.id);
  if (decisions.length > 0) out.push({ at: "2030-07-01T10:00:00Z", actor: REVIEWER, event: "review_submitted", target: run.id, data: { decisions: decisions.length } });
  for (const d of draftVersionsOf(run.id)) out.push({ at: "2030-07-01T10:30:00Z", actor: REVIEWER, event: "report_draft_edited", target: null, data: { version: d.version, issues: d.validation.issues?.length ?? 0 } });
  if (publishOf(run.id)) out.push({ at: "2030-07-01T11:00:00Z", actor: REVIEWER, event: "publish_requested", target: null, data: {} });
  if (run.status === "published") out.push({ at: "2030-07-01T11:01:00Z", actor: "agent", event: "published", target: null, data: {} });
  return out;
}

export function auditOf(rid: string): AuditResponse | undefined {
  const run = peekRun(rid);
  if (!run) return undefined;
  const link = (id: string) => {
    const r = peekRun(id);
    return r ? { id: r.id, run_no: r.run_no, status: r.status } : null;
  };
  return {
    run_id: run.id,
    events: eventsOf(run),
    input_sets: [
      {
        input_set_id: run.input_set_id ?? "00000000-0000-4000-8000-000000000000",
        previous_input_set_id: null,
        inputs: run.inputs.map((i) => ({ role: i.role, title: i.title, version_label: i.version_label, sha256: i.sha256, excluded: false })),
      },
    ],
    rule_version_ids: ["60000000-0000-4000-8000-000000000001"],
    llm_calls: [{ task: "draft", model: "claude-haiku", calls: 2, input_tokens: 4200, output_tokens: 900, cost_usd: 0.0123 }],
    previous_run: run.id === RID_R2 ? link(RID_R1) : null,
    next_run: run.id === RID_R1 ? link(RID_R2) : null,
  };
}
