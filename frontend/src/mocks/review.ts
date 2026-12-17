import { LABELS_KO, type components } from "@covlens/contracts";
import { RULES } from "./data";
import { findingDetail, listFindings } from "./findings";

type ChecklistItem = components["schemas"]["ChecklistItem"];
type ReviewRequestOut = components["schemas"]["ReviewRequestOut"];
type DecisionIn = components["schemas"]["DecisionIn"];
type PublishRequest = components["schemas"]["PublishRequest"];
type ReportDraft = components["schemas"]["ReportDraft"];
type RunDetail = components["schemas"]["RunDetail"];

// Invented review state for the mock deployment.
const checklists = new Map<string, ChecklistItem[]>();
const decided = new Map<string, DecisionIn[]>();
const published = new Map<string, PublishRequest>();
const closed = new Map<string, string>();

export function resetReview(): void {
  checklists.clear();
  decided.clear();
  published.clear();
  closed.clear();
  drafts.clear();
}

export function recordPublish(rid: string, body: PublishRequest): void {
  published.set(rid, body);
}

// D-57: the reason a reviewer gave for ending a run without publishing.
export function recordClose(rid: string, reason: string): void {
  closed.set(rid, reason);
}

export function closeReasonOf(rid: string): string | undefined {
  return closed.get(rid);
}

export function publishOf(rid: string): PublishRequest | undefined {
  return published.get(rid);
}

type ReportSection = components["schemas"]["ReportSection"];
type ReportDraftPut = components["schemas"]["ReportDraftPutRequest"];
type ValidationIssue = components["schemas"]["ValidationIssue"];
type Evidence = components["schemas"]["ReportSentence"]["evidence"];

// Saved draft versions per run; a PUT adds a version (D-42), it never overwrites.
const drafts = new Map<string, ReportDraft[]>();
export function resetDrafts(): void {
  drafts.clear();
}

const calc = (key: string): NonNullable<Evidence>[number] => ({ kind: "calc", evidence_id: `calc:${key}`, formula_id: "availability", result: 0.88 });

// A short draft built from the run's own findings; the real one comes from the draft node (03 §2.3).
function baseDraft(run: RunDetail): ReportDraft {
  const rows = listFindings(run.id, { input_set_id: null, type: null, state: null });
  return {
    run_id: run.id,
    input_set_id: run.input_set_id ?? "00000000-0000-4000-8000-000000000000",
    version: 1,
    edited_by: null,
    sections: [
      { key: "summary", title: "요약", sentences: [{ text: `${run.project.name} ${run.period_label ?? ""} 점검 결과입니다.`, evidence: [calc("summary")] }] },
      ...rows.map((r): ReportSection => ({ key: r.item_key, title: r.title, sentences: [{ text: `${r.title}: ${LABELS_KO.verdict[r.verdict]}`, evidence: [calc(r.item_key)] }] })),
    ],
    validation: { passed: true, issues: [] },
    watchlist: rows
      .filter((r) => r.verdict !== "normal")
      .map((r) => ({ finding_id: r.id, title: r.title, verdict: r.verdict, reason: `${r.verdict}: ${r.reason_codes.join(", ")}`.replace(/: $/, ""), recheck_date: r.next_test_date ?? null })),
  };
}

export function draftVersionsOf(rid: string): ReportDraft[] {
  return drafts.get(rid) ?? [];
}

export function reportDraftOf(run: RunDetail): ReportDraft {
  const saved = drafts.get(run.id);
  return saved?.[saved.length - 1] ?? baseDraft(run);
}

const FORBIDDEN = ["위법", "계약 위반이다"];

// The mock's stand-in for 03 §4.8: empty paragraph, no evidence, an unknown evidence id, a forbidden phrase, a number the run does not have.
function validate(sections: ReportDraftPut["sections"], known: ReadonlySet<string>): ValidationIssue[] {
  const out: ValidationIssue[] = [];
  const add = (section_key: string, sentence_index: number | null, code: string, detail = "") => out.push({ section_key, sentence_index, code, message: `validation ${code}`, detail });
  for (const s of sections) {
    if (s.sentences.length === 0) {
      add(s.key, null, "paragraph_empty");
      continue;
    }
    s.sentences.forEach((x, i) => {
      const ids = x.evidence_ids ?? [];
      if (ids.length === 0) add(s.key, i, "missing_evidence");
      for (const id of ids) if (!known.has(id)) add(s.key, i, "unknown_evidence", id);
      const phrase = FORBIDDEN.find((p) => x.text.includes(p));
      if (phrase) add(s.key, i, "forbidden_phrase", phrase);
      const odd = x.text.match(/99\.9/);
      if (odd) add(s.key, i, "number_mismatch", odd[0]);
    });
  }
  return out;
}

export function putDraft(run: RunDetail, body: ReportDraftPut, by: string): ReportDraft {
  const prev = reportDraftOf(run);
  const base = baseDraft(run);
  const evidence = new Map<string, NonNullable<Evidence>[number]>();
  for (const sec of [...base.sections, ...prev.sections]) for (const x of sec.sentences) for (const e of x.evidence ?? []) evidence.set(e.evidence_id, e);
  const titles = new Map(base.sections.map((s) => [s.key, s.title]));
  const issues = validate(body.sections, new Set(evidence.keys()));
  const next: ReportDraft = {
    run_id: run.id,
    input_set_id: prev.input_set_id,
    version: prev.version + 1,
    edited_by: by,
    sections: body.sections.map((s) => ({
      key: s.key,
      title: titles.get(s.key) ?? s.key,
      sentences: s.sentences.map((x) => ({ text: x.text, evidence: (x.evidence_ids ?? []).flatMap((id) => evidence.get(id) ?? []) })),
    })),
    validation: { passed: issues.length === 0, issues },
    watchlist: prev.watchlist,
  };
  drafts.set(run.id, [...(drafts.get(run.id) ?? []), next]);
  return next;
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
      why: "pending_approval",
      options: [],
      status: "pending",
      evidence,
      impact: { slot_key: "availability", status: "proposed" },
    },
    {
      id: id(2),
      kind: "mapping",
      target_id: "mapping:mock-availability",
      title: "모델 매핑",
      why: "모델 셀 Inputs!B2의 매핑이 확인되지 않았습니다.",
      options: [],
      status: "pending",
      evidence: [],
      impact: { metric: "availability", model_cell_id: "50000000-0000-4000-8000-000000000001" },
    },
    {
      id: id(3),
      kind: "interpretation",
      target_id: "interpretation:mock-cod",
      title: "상업운전개시일 해석",
      why: "조항이 두 가지로 읽혀 해석을 골라야 합니다.",
      options: [
        { value: "A", label: "해석 A · 시험 완료일", preview: { results: [{ item_key: "availability", verdict: "suspected_breach", result: 0.88 }] } },
        { value: "B", label: "해석 B · 계통 연결일", preview: { results: [{ item_key: "availability", verdict: "normal", result: 0.9 }] } },
      ],
      status: "pending",
      evidence: [],
      impact: { slot_key: "cod", status: "proposed" },
    },
    {
      id: id(4),
      kind: "version_conflict",
      target_id: "40000000-0000-4000-8000-0000000000c0",
      title: "VL_조건서.pdf",
      why: "version_conflict",
      options: [
        { value: "40000000-0000-4000-8000-0000000000c1", label: "v1", preview: { valid_from: "2030-01-01", valid_to: "2030-06-30" } },
        { value: "40000000-0000-4000-8000-0000000000c2", label: "v2", preview: { valid_from: "2030-04-01", valid_to: null } },
      ],
      status: "pending",
      evidence: [],
      impact: { document_id: "40000000-0000-4000-8000-0000000000c0", role: "contract" },
    },
    {
      id: id(5),
      kind: "rule",
      target_id: "rule:mock-restoration-ref",
      title: "원상복구 규칙",
      why: "cross_reference_mismatch",
      options: [],
      status: "pending",
      evidence,
      impact: {
        slot_key: "restoration",
        cross_references: [{ clause_no: "10.1", written: "제 12조", suggested: "제 14조", expected: "원상복구 의무를 정한 조항" }],
      },
    },
    {
      id: id(6),
      kind: "missing_type",
      target_id: "missing_type:force_majeure",
      title: "불가항력 조항",
      why: "no_evidence",
      options: [],
      status: "pending",
      evidence: [],
      impact: { clause_type: "force_majeure", always_extract: true },
    },
  ];
}

export function recordDecisions(rid: string, decisions: DecisionIn[]): void {
  decided.set(rid, [...(decided.get(rid) ?? []), ...decisions]);
}

export function decisionsOf(rid: string): DecisionIn[] {
  return decided.get(rid) ?? [];
}
