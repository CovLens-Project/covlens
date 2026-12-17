import type { components } from "@covlens/contracts";
import { PID_AT, PID_VL, PROJECTS } from "./data";
import { RID_R1, RID_R2, listFindings } from "./findings";
import { runSummary as summary } from "./assets";

type DashboardResponse = components["schemas"]["DashboardResponse"];
type ProjectRef = components["schemas"]["ProjectRef"];

const ref = (pid: string): ProjectRef => {
  const p = PROJECTS.find((x) => x.id === pid);
  if (!p) throw new Error(`unknown mock project ${pid}`);
  return { id: p.id, code: p.code, name: p.name };
};

// Mirrors wireframe v3's dashboard: one decision on a follow-up, then preparation work per asset.
export function dashboard(period: string | null): DashboardResponse {
  const r1 = summary(RID_R1);
  const r2 = summary(RID_R2);
  return {
    periods: [
      { key: "2030q1", label: "2030/31 1분기" },
      { key: "2030q2", label: "2030/31 2분기" },
    ],
    period: period ?? "2030q2",
    kpis: { assets: PROJECTS.length, checks_done: 1, checks_total: 2, suspected_breach: r2.counts.suspected_breach, caution: r2.counts.caution, undeterminable: r2.counts.undeterminable, review_pending: 5 },
    status_counts: { published: 1, waiting_review: 1 },
    todos: [
      { kind: "decision", task: "follow_up", project: ref(PID_VL), count: 1, title: "운영사에 보호계전기 오동작 재발 방지 조치 결과 받기", report: "2030/31 1분기 보고서 v1", owner: "자산운용팀", due: "2030-09-30", overdue: true },
      { kind: "decision", task: "failed_documents", project: ref(PID_VL), count: 1, overdue: false },
      { kind: "prep", task: "mapping_approval", project: ref(PID_AT), count: 8, overdue: false },
      { kind: "prep", task: "rule_extraction", project: ref(PID_AT), count: 1, overdue: false },
      { kind: "prep", task: "mapping_approval", project: ref(PID_VL), count: 1, overdue: false },
      { kind: "prep", task: "rule_approval", project: ref(PID_VL), count: 2, overdue: false },
    ],
    attention_findings: listFindings(RID_R2, { input_set_id: null, type: null, state: null })
      .filter((f) => f.verdict !== "normal")
      // The server orders by verdict only: suspected breach, caution, undeterminable.
      .sort((a, b) => ["suspected_breach", "caution", "undeterminable"].indexOf(a.verdict) - ["suspected_breach", "caution", "undeterminable"].indexOf(b.verdict))
      .map((finding) => ({ finding, project: ref(PID_VL), run_no: r2.run_no, period_label: "2030/31 1분기" })),
    risky_assets: [...PROJECTS],
    recent_runs: [
      { run: r2, period_label: "2030/31 1분기", reason: "quarter_close", report_version: null },
      { run: r1, period_label: "2030/31 1분기", reason: "quarter_close", report_version: 1 },
    ],
    refreshed_at: "2030-10-01T00:00:00Z",
  };
}
