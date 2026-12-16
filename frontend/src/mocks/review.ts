import { LABELS_KO, type components } from "@covlens/contracts";
import { RULES } from "./data";
import { findingDetail, listFindings } from "./findings";

type ChecklistItem = components["schemas"]["ChecklistItem"];
type ReviewRequestOut = components["schemas"]["ReviewRequestOut"];
type DecisionIn = components["schemas"]["DecisionIn"];
type PublishRequest = components["schemas"]["PublishRequest"];
type ReportDraft = components["schemas"]["ReportDraft"];
type RunDetail = components["schemas"]["RunDetail"];

// Invented review state for the mock deployment; every title and note says it is a mock.
const checklists = new Map<string, ChecklistItem[]>();
const decided = new Map<string, DecisionIn[]>();
const published = new Map<string, PublishRequest>();

export function resetReview(): void {
  checklists.clear();
  decided.clear();
  published.clear();
}

export function recordPublish(rid: string, body: PublishRequest): void {
  published.set(rid, body);
}

export function publishOf(rid: string): PublishRequest | undefined {
  return published.get(rid);
}

// A short draft built from the run's own findings; the real one comes from the draft node (03 §2.3).
export function reportDraftOf(run: RunDetail): ReportDraft {
  const rows = listFindings(run.id, { input_set_id: null, type: null, state: null });
  return {
    run_id: run.id,
    input_set_id: run.input_set_id ?? "00000000-0000-4000-8000-000000000000",
    version: 1,
    edited_by: null,
    sections: [
      { key: "summary", title: "요약", sentences: [{ text: `${run.project.name} ${run.period_label ?? ""} 점검 결과입니다.`, evidence: [] }] },
      { key: "findings", title: "항목별 결과", sentences: rows.map((r) => ({ text: `${r.title}: ${LABELS_KO.verdict[r.verdict]}`, evidence: [] })) },
    ],
    validation: { passed: true, issues: [] },
  };
}

export function checklistOf(rid: string): ChecklistItem[] {
  let items = checklists.get(rid);
  if (!items) {
    items = listFindings(rid, { input_set_id: null, type: null, state: null }).map(
      (f): ChecklistItem => ({ finding_id: f.id, item_key: f.item_key, title: f.title, status: "unchecked", note: null, checked_by: null, checked_at: null }),
    );
    checklists.set(rid, items);
  }
  return items;
}

export function allChecked(rid: string): boolean {
  return checklistOf(rid).every((i) => i.status !== "unchecked");
}

// Test and demo helper: marks every item as agreed.
export function checkAll(rid: string, by: string): void {
  for (const i of checklistOf(rid)) {
    i.status = "agreed";
    i.note = "확인 완료";
    i.checked_by = by;
    i.checked_at = "2030-07-01T10:00:00Z";
  }
}

export function putChecklist(rid: string, fid: string, status: "agreed" | "disagreed", note: string, by: string): ChecklistItem | undefined {
  const item = checklistOf(rid).find((i) => i.finding_id === fid);
  if (!item) return undefined;
  item.status = status;
  item.note = note;
  item.checked_by = by;
  item.checked_at = "2030-07-01T10:00:00Z";
  return item;
}

export function requestsOf(rid: string): ReviewRequestOut[] {
  const evidence = findingDetail(listFindings(rid, { input_set_id: null, type: null, state: null })[0]?.id ?? "")?.evidence.slice(0, 1) ?? [];
  const id = (n: number) => `d0000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
  return [
    {
      id: id(1),
      kind: "rule",
      target_id: RULES[0]?.id ?? "",
      title: "가용률 규칙",
      why: "규칙이 아직 승인되지 않았습니다.",
      options: [],
      status: "open",
      evidence,
      impact: { findings: 2 },
    },
    {
      id: id(2),
      kind: "mapping",
      target_id: "mapping:mock-availability",
      title: "모델 매핑",
      why: "모델 셀 Inputs!B2의 매핑이 확인되지 않았습니다.",
      options: [],
      status: "open",
      evidence: [],
      impact: { findings: 1 },
    },
    {
      id: id(3),
      kind: "interpretation",
      target_id: "interpretation:mock-cod",
      title: "상업운전개시일 해석",
      why: "조항이 두 가지로 읽혀 해석을 골라야 합니다.",
      options: [
        { value: "A", label: "해석 A · 시험 완료일", preview: { verdict: "suspected_breach" } },
        { value: "B", label: "해석 B · 계통 연결일", preview: { verdict: "normal" } },
      ],
      status: "open",
      evidence: [],
      impact: { findings: 1 },
    },
  ];
}

export function recordDecisions(rid: string, decisions: DecisionIn[]): void {
  decided.set(rid, [...(decided.get(rid) ?? []), ...decisions]);
}

export function decisionsOf(rid: string): DecisionIn[] {
  return decided.get(rid) ?? [];
}
