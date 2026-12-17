import type { components } from "@covlens/contracts";
import { PID_AT, PID_VL, PROJECTS } from "./data";

type FindingDetail = components["schemas"]["FindingDetail"];
type FindingRow = components["schemas"]["FindingRow"];
type RunDetail = components["schemas"]["RunDetail"];
type Verdict = components["schemas"]["Verdict"];
type Evidence = FindingDetail["evidence"][number];

// Invented scenes that echo CASE-1 to CASE-3 in shape only; every value is made up and marked mock (CLAUDE.md rules 2 and 3).
export const RID_R1 = "90000000-0000-4000-8000-0000000000f1";
export const RID_R2 = "90000000-0000-4000-8000-0000000000f2";
export const RID_FAILED = "90000000-0000-4000-8000-0000000000f3";
export const ISET_R1 = "a0000000-0000-4000-8000-0000000000f1";
export const ISET_R2 = "a0000000-0000-4000-8000-0000000000f2";

const S3 = "http://mock-s3.local";
const fid = (n: number) => `b0000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

export const clauseEvidence: Evidence = {
  kind: "clause",
  evidence_id: "clause:mock-a",
  document_title: "VL_조건서.pdf",
  version_label: "v1",
  clause_no: "조건 A",
  excerpt: "Clause 4.2 The minimum availability for the quarter shall be 87%.",
  translation_ko: "조건 A에서 해당 분기의 가용률은 87% 이상이다.",
  translation_status: "done",
  page: 1,
  page_image_url: `${S3}/covlens/pages/1.png`,
  bbox: [0.1, 0.2, 0.6, 0.28],
  source_url: null,
};
// Not redistributable: no page image, only the excerpt and the public source link.
export const clauseNoImage: Evidence = {
  ...clauseEvidence,
  evidence_id: "clause:mock-b",
  document_title: "VL_인가문서.pdf",
  clause_no: "조건 B",
  excerpt: "Clause 3.1 The start date shall be confirmed by the operator.",
  translation_ko: null,
  translation_status: "pending",
  page_image_url: null,
  bbox: null,
  source_url: "https://mock-source.example/license",
};
const cellEvidence: Evidence = { kind: "model_cell", evidence_id: "cell:mock", sheet: "Inputs", cell: "B2", value: 89, is_mock: true, model_version: "v1" };
const rowEvidence: Evidence = { kind: "actual_row", evidence_id: "row:mock-7", document_title: "VL_운영기록.csv", row: 7, is_mock: true };
const docEvidence: Evidence = { kind: "document", evidence_id: "doc:mock", document_title: "VL_운영기록.csv", role: "actuals", is_mock: true };
const calcEvidence: Evidence = { kind: "calc", evidence_id: "calc:mock-av", formula_id: "mock.availability.v1", result: 88 };

const availabilityCalc = {
  formula_id: "mock.availability.v1",
  formula_version: "v1",
  inputs: [
    { name: "운영 가능 시간", value: 1925, unit: "h", evidence_id: "row:mock-7" },
    { name: "기간 시간", value: 2190, unit: "h", evidence_id: null },
  ],
  result: 88,
  outputs: { availability_pct: 88 },
};

const marginCalc = {
  formula_id: "vl.margin_to_min",
  formula_version: "1",
  inputs: [{ name: "minimum_ratio", value: 0.8, unit: null, evidence_id: null }],
  result: 823480,
  input_values: { minimum_ratio: 0.8 },
  outputs: { margin_mwh: 823480, full_outage_hours: 588.2 },
};

// Mock COD item in the shape of the real records: three calcs, the delay one is the item's own (I-49).
const codDelayCalc = {
  formula_id: "at.cod_delay_days",
  formula_version: "1",
  inputs: [],
  result: 152,
  input_values: { contract_cod: "2019-06-30", actual_cod: "2019-11-29" },
  outputs: { delay_days: 152, late: true },
};
const codTerminationCalc = {
  formula_id: "at.termination_right_date",
  formula_version: "1",
  inputs: [{ name: "months_after_cod", value: 12, unit: null, evidence_id: null }],
  result: 0,
  input_values: { contract_cod: "2019-06-30", months_after_cod: 12, as_of: "2019-12-31" },
  outputs: { termination_request_from: "2020-06-30", reached: false },
};
const codChangeLimitCalc = {
  formula_id: "at.cod_change_limit",
  formula_version: "1",
  inputs: [{ name: "max_years", value: 3, unit: null, evidence_id: null }],
  result: 1,
  input_values: { contract_cod: "2019-06-30", max_years: 3, as_of: "2019-11-29" },
  outputs: { latest_changed_cod: "2022-06-30", within_limit: true },
};

type Tagged = { type: "consistency" | "compliance" | "deviation"; detail: FindingDetail };

const RULE_TITLES: Record<string, string[]> = {
  availability: ["가용률 목표 조항", "최소 가용률 조항"],
  excused_outage: ["제외 정전 조항"],
  commercial_operation_date: ["상업운전 개시 조항"],
  cause_analysis: ["실적 괴리 기준"],
};

function detail(n: number, iset: string, rid: string, over: Partial<FindingDetail> & Pick<FindingDetail, "item_key" | "title" | "verdict">): FindingDetail {
  return {
    id: fid(n),
    run_id: rid,
    input_set_id: iset,
    stage: 2,
    reason_codes: [],
    flags: [],
    overridden_by_review: false,
    evidence: [],
    interpretation_results: [],
    rule_titles: RULE_TITLES[over.item_key] ?? [],
    ...over,
  };
}

const unexplained: FindingDetail["explanation"] = {
  unexplained: true,
  residual_ratio: 0.4,
  // Shape of explain.py `_factor_rows`: MWh per factor, the residual last.
  factors: [
    { key: "residual", kind: "residual", value: 152340, unit: "MWh" },
    { key: "OUT-2025-03", kind: "outage_event", value: 98200.5, unit: "MWh" },
    { key: "model_assumption", kind: "model_assumption", value: 365800, unit: "MWh" },
    { key: "OUT-2025-01", kind: "outage_event", value: 41000, unit: "MWh" },
  ],
  questions: ["정전 기록과 승인된 제외 정전 증빙을 확인해 주세요."],
  hypotheses: [
    { text: "계획 정비·고장 정전", outcome: "uncertain", evidence: [docEvidence] },
    { text: "외부 계통 사고", outcome: "no_evidence", evidence: [] },
    { text: "측정 누락", outcome: "refuted", evidence: [rowEvidence] },
    { text: "운영사 보고 지연", outcome: "supported", evidence: [calcEvidence] },
  ],
};

function r2(): Tagged[] {
  return [
    {
      type: "compliance",
      detail: detail(21, ISET_R2, RID_R2, {
        item_key: "availability",
        title: "가용률",
        verdict: "normal",
        flags: ["pending_approval", "provisional"],
        reason_codes: [],
        consistency: { result: "mismatch", contract_value: 87, model_value: 89 },
        compliance: { value: 88, threshold: 87, margin: { value: 823480, unit: "MWh" }, calc: availabilityCalc },
        calcs: [availabilityCalc, marginCalc],
        deviation: { value: -1, unit: "%p", material: false },
        next_test_date: "2030-06-30",
        evidence: [clauseEvidence, cellEvidence, rowEvidence, docEvidence, calcEvidence],
      }),
    },
    {
      type: "consistency",
      detail: detail(22, ISET_R2, RID_R2, {
        item_key: "excused_outage",
        title: "제외 정전 승인",
        verdict: "undeterminable",
        flags: ["human_check"],
        reason_codes: ["NO_EVIDENCE", "VERSION_CONFLICT"],
        next_test_date: "2030-06-30",
        evidence: [clauseNoImage],
      }),
    },
    {
      type: "compliance",
      detail: detail(23, ISET_R2, RID_R2, {
        item_key: "commercial_operation_date",
        title: "상업운전개시일",
        verdict: "suspected_breach",
        flags: ["pending_approval"],
        reason_codes: ["COMPLIANCE_NOT_MET", "MODEL_MISMATCH"],
        consistency: { result: "match", contract_value: 20300516, model_value: 20300516 },
        compliance: { value: 152, threshold: 0, margin: { value: -152, unit: "days" }, calc: codDelayCalc },
        calcs: [codTerminationCalc, codDelayCalc, codChangeLimitCalc],
        deviation: { value: 2, unit: "일", material: true },
        evidence: [clauseEvidence, cellEvidence],
        interpretation_results: [
          { label: "해석 A", description: "개시일은 시험 완료일로 본다.", verdict: "suspected_breach", calc: { formula_id: "mock.cod.v1", formula_version: "v1", inputs: [{ name: "지연 일수", value: 2, unit: "일", evidence_id: null }], result: 2 } },
          { label: "해석 B", description: "개시일은 계통 연결일로 본다.", verdict: "normal", calc: { formula_id: "mock.cod.v1", formula_version: "v1", inputs: [{ name: "지연 일수", value: 0, unit: "일", evidence_id: null }], result: 0 } },
        ],
      }),
    },
    {
      type: "deviation",
      detail: detail(24, ISET_R2, RID_R2, {
        item_key: "cause_analysis",
        title: "원인 분석: 원인 미확정",
        verdict: "caution",
        flags: ["unexplained", "provisional"],
        reason_codes: ["MARGIN_BELOW_THRESHOLD"],
        deviation: { value: -4, unit: "%p", material: true },
        explanation: unexplained,
        evidence: [rowEvidence],
      }),
    },
  ];
}

function r1(): Tagged[] {
  return [
    {
      type: "compliance",
      detail: detail(11, ISET_R1, RID_R1, {
        item_key: "availability",
        title: "가용률",
        verdict: "undeterminable",
        flags: ["pending_approval"],
        reason_codes: ["NO_CRITERION", "INTERPRETATION_UNRESOLVED"],
        consistency: null,
        compliance: { value: null, threshold: 87, margin: null, calc: null },
        evidence: [clauseEvidence],
      }),
    },
    {
      type: "consistency",
      detail: detail(12, ISET_R1, RID_R1, {
        item_key: "excused_outage",
        title: "제외 정전 승인",
        verdict: "undeterminable",
        flags: ["human_check"],
        reason_codes: ["MISSING_INPUT"],
        evidence: [],
      }),
    },
  ];
}

const SETS = { [ISET_R1]: r1(), [ISET_R2]: r2() } as const;
const ALL: readonly Tagged[] = [...SETS[ISET_R1], ...SETS[ISET_R2]];

const toRow = (d: FindingDetail): FindingRow => ({
  id: d.id,
  run_id: d.run_id,
  input_set_id: d.input_set_id,
  item_key: d.item_key,
  title: d.title,
  stage: d.stage,
  verdict: d.verdict,
  reason_codes: d.reason_codes,
  flags: d.flags,
  overridden_by_review: d.overridden_by_review,
  rule_titles: d.rule_titles ?? [],
  next_test_date: d.next_test_date ?? null,
});

// A run's own set: seeded R1 shows the first round, every other run shows the supplemented round.
export function inputSetOfRun(rid: string): string {
  return rid === RID_R1 ? ISET_R1 : ISET_R2;
}

export function listFindings(rid: string, q: { input_set_id: string | null; type: string | null; state: string | null }): FindingRow[] {
  const iset = q.input_set_id !== null && q.input_set_id in SETS ? q.input_set_id : inputSetOfRun(rid);
  const rows = SETS[iset as keyof typeof SETS] ?? [];
  return rows
    .filter((t) => q.type === null || q.type === "" || t.type === q.type)
    .filter((t) => q.state === null || q.state === "" || t.detail.verdict === q.state)
    .map((t) => ({ ...toRow(t.detail), run_id: rid }));
}

export function findingDetail(id: string): FindingDetail | undefined {
  return ALL.find((t) => t.detail.id === id)?.detail;
}

const VERDICTS: readonly Verdict[] = ["normal", "caution", "suspected_breach", "undeterminable"];

export function countsOf(iset: string): RunDetail["counts"] {
  const rows = SETS[iset as keyof typeof SETS] ?? [];
  const counts = { normal: 0, caution: 0, suspected_breach: 0, undeterminable: 0, human_check: 0, pending_approval: 0, excluded: iset === ISET_R2 ? 2 : 0, unevaluated: iset === ISET_R2 ? 1 : 0 };
  for (const { detail: d } of rows) {
    counts[d.verdict] += 1;
    if (d.flags.includes("human_check")) counts.human_check += 1;
    if (d.flags.includes("pending_approval")) counts.pending_approval += 1;
  }
  return counts;
}
export { VERDICTS };

// Two fixed rounds of one project so the round switch and the before/after diff are reachable (06 screen 65).
export function seededRuns(base: Pick<RunDetail, "steps" | "inputs">): Map<string, RunDetail> {
  const project = PROJECTS.find((p) => p.id === PID_VL);
  const common = {
    project: { id: PID_VL, code: project?.code ?? "VL-001", name: project?.name ?? "Viking Link" },
    reference_date: "2030-06-30",
    status: "waiting_review" as const,
    current_node: "review_gate",
    created_at: "2030-07-01T09:00:00Z",
    updated_at: "2030-07-01T09:00:00Z",
    steps: base.steps,
    inputs: base.inputs,
    exclusions: [],
    missing: [],
    warnings: [],
    period_label: "2030/31 1분기",
    reason: "quarter_close" as const,
    next_test_date: "2030-06-30",
    rules_label: "규칙 v1 (승인 6개)",
  };
  const first: RunDetail = { ...common, id: RID_R1, run_no: "VL-001-R1", period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, counts: countsOf(ISET_R1), parent_run_id: null, input_set_id: ISET_R1, revision: 1 };
  const second: RunDetail = { ...common, id: RID_R2, run_no: "VL-001-R2", period: { start: "2030-04-01", end: "2030-06-30", tz: "UTC" }, counts: countsOf(ISET_R2), parent_run_id: RID_R1, previous_run_no: "VL-001-R1", input_set_id: ISET_R2, revision: 2,
    excluded_items: [
      { title: "상·하한 정산", rule_titles: ["가용률 배율 조항", "정산 시점 조항"], reason: "not_yet_due", due_date: "2033-03-31" },
      { title: "규제 시작일", rule_titles: ["규제 시작일 연기 결정"], reason: "out_of_period", due_date: "2028-01-01" },
    ] };
  // A run that stopped in the compare step (screen 64); it belongs to the other asset so the VL scenes stay as they are.
  const failedSteps = base.steps.map((s) => (s.node === "compare" ? { ...s, status: "failed" as const, ended_at: null } : s.stage === 3 || s.node === "compare" ? { ...s, status: "pending" as const, ended_at: null } : s));
  const failed: RunDetail = {
    ...common,
    id: RID_FAILED,
    run_no: "ATS-001-R1",
    project: { id: PID_AT, code: "ATS-001", name: "AT Solar" },
    status: "failed",
    current_node: "compare",
    period: { start: "2030-01-01", end: "2030-03-31", tz: "UTC" },
    period_label: "2030 1분기",
    reference_date: "2030-03-31",
    counts: { caution: 0, human_check: 0, normal: 0, pending_approval: 0, suspected_breach: 0, undeterminable: 0, excluded: 0, unevaluated: 0 },
    steps: failedSteps,
    warnings: [{ code: "COMPARE_FAILED", message: "대조 단계에서 계산 입력을 읽지 못했습니다." }],
    revision: 1,
    input_set_id: null,
    parent_run_id: null,
  };
  return new Map([
    [RID_R1, first],
    [RID_R2, second],
    [RID_FAILED, failed],
  ]);
}
