import type { components } from "@covlens/contracts";

type ProjectSummary = components["schemas"]["ProjectSummary"];
type ProjectDetail = components["schemas"]["ProjectDetail"];
type DocumentDetail = components["schemas"]["DocumentDetail"];
type DocumentVersionOut = components["schemas"]["DocumentVersionOut"];
type ClauseOut = components["schemas"]["ClauseOut"];
type RuleVersionDetail = components["schemas"]["RuleVersionDetail"];
type MappingOut = components["schemas"]["MappingOut"];
type MappingDetail = components["schemas"]["MappingDetail"];

const MOCK_S3_URL = "https://mock-s3.local";

// Invented names and sentences only: nothing here comes from real contracts (CLAUDE.md rule 2).
export const PID_VL = "10000000-0000-4000-8000-0000000000a1";
export const PID_AT = "10000000-0000-4000-8000-0000000000a2";
export const PID_EMPTY = "10000000-0000-4000-8000-0000000000a3";

const RUN = {
  id: "90000000-0000-4000-8000-0000000000f2",
  run_no: "VL-001-R2",
  status: "waiting_review",
  period_start: "2030-04-01",
  period_end: "2030-06-30",
  updated_at: "2030-10-01T09:00:00Z",
  period_label: "2030/31 1분기",
  counts: { normal: 1, caution: 1, suspected_breach: 1, undeterminable: 1, human_check: 1, pending_approval: 2, excluded: 2, unevaluated: 1 },
  created_at: "2030-10-01T00:30:00Z",
  review_tally: { decisions: 2, checklist: 4, checklist_unchecked: 3 },
} as const satisfies NonNullable<ProjectSummary["latest_run"]>;

export const PROJECTS = [
  {
    id: PID_VL,
    code: "VL-001",
    name: "Viking Link",
    language: "en",
    latest_run: RUN,
    profile: { asset_type: "subsea_interconnector", capacity: { value: 1.4, unit: "GW" }, strategy: "grid_infra", country: "GB" },
    readiness: "pending",
    review_pending: 2,
    next_test_date: "2031-03-31",
    latest_actual_date: "2030-09-30",
    archived: false,
  },
  {
    id: PID_AT,
    code: "ATS-001",
    name: "AT Solar",
    language: "es",
    latest_run: null,
    profile: { asset_type: "solar", capacity: { value: 180, unit: "MW" }, strategy: "renewables", country: "MX" },
    readiness: "pending",
    review_pending: 3,
    next_test_date: "2031-06-30",
    latest_actual_date: "2030-06-30",
    archived: false,
  },
] as const satisfies readonly ProjectSummary[];

export function projectDetail(p: ProjectSummary): ProjectDetail {
  const vl = p.id === PID_VL;
  return {
    ...p,
    auto_publish: false,
    document_count: vl ? 4 : 0,
    documents_ready: vl ? 3 : 0,
    rules_summary: vl ? { extracted: true, rules_approved: 4, rules_total: 6, mappings_approved: 1, mappings_total: 2 } : { extracted: false, rules_approved: 0, rules_total: 0, mappings_approved: 0, mappings_total: 0 },
    actuals_count: vl ? 3 : 0,
    run_count: vl ? 2 : 0,
  };
}

function version(id: string, documentId: string, over: Partial<DocumentVersionOut> = {}): DocumentVersionOut {
  return {
    id,
    document_id: documentId,
    version_label: "v1",
    valid_from: "2030-01-01",
    valid_to: null,
    language: "en",
    is_mock: true,
    redistributable: true,
    sha256: "0".repeat(64),
    size: 1024,
    mime: "application/pdf",
    ingest_status: "done",
    text_extractable: true,
    note: null,
    created_at: "2030-01-02T00:00:00Z",
    ...over,
  };
}

export const DID_CONTRACT = "30000000-0000-4000-8000-000000000001";
export const DID_MODEL = "30000000-0000-4000-8000-000000000002";
export const DID_ACTUALS = "30000000-0000-4000-8000-000000000003";
export const DID_FAILED = "30000000-0000-4000-8000-000000000004";
export const VID_CONTRACT = "40000000-0000-4000-8000-000000000001";
export const VID_FAILED = "40000000-0000-4000-8000-000000000004";
export const VID_CONTRACT_V1 = "40000000-0000-4000-8000-000000000005";
export const VID_MODEL = "40000000-0000-4000-8000-000000000002";
export const VID_ACTUALS = "40000000-0000-4000-8000-000000000003";

function doc(
  id: string,
  role: DocumentDetail["role"],
  folder: string,
  title: string,
  v: DocumentVersionOut,
  extra: Partial<DocumentDetail> = {},
): DocumentDetail {
  return {
    id,
    project_id: PID_VL,
    role,
    folder,
    title,
    is_mock: true,
    source_url: "https://example.test/mock-source",
    latest_version: v,
    versions: [v],
    ingest_failures: [],
    ...extra,
  };
}

export const DOCUMENTS: DocumentDetail[] = [
  // Two versions, newest first like the API: v2 is the one with clauses A-D, v1 is the older text.
  (() => {
    const v2 = version(VID_CONTRACT, DID_CONTRACT, { version_label: "v2", valid_from: "2030-01-01" });
    const v1 = version(VID_CONTRACT_V1, DID_CONTRACT, { version_label: "v1", valid_from: "2029-01-01", valid_to: "2029-12-31", created_at: "2029-01-02T00:00:00Z" });
    return doc(DID_CONTRACT, "contract", "계약·규제", "VL_조건서.pdf", v2, { versions: [v2, v1] });
  })(),
  doc(
    DID_MODEL,
    "model",
    "재무모델",
    "VL_모델.xlsx",
    version(VID_MODEL, DID_MODEL, { mime: "application/vnd.ms-excel" }),
  ),
  doc(
    DID_ACTUALS,
    "actuals",
    "운영실적",
    "VL_운영기록.csv",
    version(VID_ACTUALS, DID_ACTUALS, { mime: "text/csv" }),
  ),
  doc(
    DID_FAILED,
    "reference",
    "기술실사",
    "VL_누락증빙.pdf",
    version(VID_FAILED, DID_FAILED, { ingest_status: "failed", redistributable: false, text_extractable: false }),
    { ingest_failures: [{ version_id: VID_FAILED, message: "text extraction failed: unreadable file", attempts: 3 }] },
  ),
];

function clause(n: string, over: Partial<ClauseOut>): ClauseOut {
  return {
    id: `50000000-0000-4000-8000-0000000000${n.charCodeAt(0)}`,
    evidence_id: `clause:mock:${n}`,
    clause_no: n,
    heading: null,
    excerpt: "",
    language: "en",
    needs_source_check: false,
    page_from: 1,
    page_to: 1,
    labels: [],
    refs: [],
    translation: { status: "done", text_ko: null, check_notes: [] },
    ...over,
  };
}

export const CLAUSES: ClauseOut[] = [
  clause("A", {
    heading: "조건 A",
    excerpt: "Clause 4.2 The minimum availability for the quarter shall be 87%.",
    labels: ["availability"],
    translation: { status: "done", text_ko: "조건 A에서 해당 분기의 가용률은 87% 이상이다.", check_notes: [] },
  }),
  clause("B", {
    heading: "조건 B",
    excerpt: "Clause 7.1 The supporting evidence for the exception shall be supplied by the operator.",
    needs_source_check: true,
    refs: [{ to_clause_no: "Z9", kind: "cross_ref", broken: true, mismatch: false, check_note: null, suggested_target: "A" }],
    translation: { status: "check_failed", text_ko: "이 항목의 예외는 별도 증빙으로 확인한다.", check_notes: ["number mismatch between the source and the translation"] },
  }),
  clause("C", {
    heading: "조건 C",
    excerpt: "Cláusula 4.3 La disponibilidad mínima será confirmada por el operador.",
    page_from: 2,
    page_to: 3,
    refs: [{ to_clause_no: "A", kind: "definition", broken: false, mismatch: true, check_note: null, suggested_target: null }],
    translation: { status: "pending", text_ko: null, check_notes: [] },
  }),
  clause("D", {
    heading: "조건 D",
    excerpt: "Clause 8.1 Reporting shall be due within ten days.",
    page_from: null,
    page_to: null,
    translation: { status: "failed", text_ko: null, check_notes: [] },
  }),
];

// The older contract version: A reads differently, B is unchanged, E is gone from v2 (so C and D are new).
export function clausesOf(vid: string): ClauseOut[] {
  if (vid === VID_CONTRACT) return CLAUSES;
  if (vid !== VID_CONTRACT_V1) return [];
  const a = CLAUSES[0]!;
  const b = CLAUSES[1]!;
  return [
    { ...a, excerpt: "Clause 4.2 The minimum availability for the quarter shall be 85%.", translation: { status: "done", text_ko: "조건 A에서 해당 분기의 가용률은 85% 이상이다.", check_notes: [] } },
    b,
    clause("E", { heading: "조건 E", excerpt: "Clause 9.1 A step-in notice shall be required.", translation: { status: "done", text_ko: "조건 E에서 개입 통지가 필요하다.", check_notes: [] } }),
  ];
}

// Rules and mappings: invented values, every item marked as mock.
const rid = (n: number) => `a0000000-0000-4000-8000-00000000000${n}`;
export const RID_REUSED = rid(1);
export const RID_PENDING = rid(2);
export const RID_NEEDS_HUMAN = rid(3);
export const RID_RUN_APPROVED = rid(4);
export const RID_REVISED = rid(5);
const USER_OPERATOR = "00000000-0000-4000-8000-000000000001";
const USER_REVIEWER = "00000000-0000-4000-8000-000000000002";

function rule(n: number, over: Partial<RuleVersionDetail>): RuleVersionDetail {
  return {
    id: rid(n),
    project_id: PID_VL,
    slot_key: `AV-0${n}`,
    metric: "가용률",
    comparator: ">=",
    threshold: { value: 87, unit: "%" },
    status: "reused",
    author: "llm:mock-extractor",
    is_mock: true,
    period: "2분기",
    consequence: "내부 검토 요청",
    formula_id: "vl.margin_to_min",
    quote: null,
    deductions: [],
    approvals: [],
    evidence: [],
    interpretations: null,
    supersedes_id: null,
    input_refs: [],
    ...over,
  };
}

// Oldest first: the list shows only the newest version of each slot (D-46); the old one stays reachable by id.
export const RID_OLD_AV01 = rid(6);
export const RULES: RuleVersionDetail[] = [
  rule(6, { status: "human_revised", slot_key: "AV-01", threshold: { value: 85, unit: "%" }, author: "user:mock-reviewer" }),
  rule(1, {
    status: "reused",
    quote: "Clause 4.2 The minimum availability for the quarter shall be 87%.",
    approvals: [{ approved_by: USER_REVIEWER, approved_at: "2030-06-01T09:00:00Z", run_id: null, revoked_reason: null }],
    evidence: [
      {
        kind: "clause",
        evidence_id: "clause:mock:A",
        document_title: "VL_조건서.pdf",
        version_label: "v1",
        clause_no: "A",
        excerpt: "Clause 4.2 The minimum availability for the quarter shall be 87%.",
        translation_status: "done",
        translation_ko: "조건 A에서 해당 분기의 가용률은 87% 이상이다.",
        page: 1,
        bbox: [0.1, 0.2, 0.6, 0.28],
        page_image_url: `${MOCK_S3_URL}/covlens/pages/1.png`,
        source_url: "https://example.test/mock-source",
      },
    ],
  }),
  rule(2, {
    status: "pending_approval",
    slot_key: "AV-02",
    metric: "제외 정전 적용 요건",
    // Reads the outage-hours mapping as an input, so the mapping detail shows a rule that is not its own metric.
    input_refs: ["정전 시간"],
    threshold: { value: "근거 미확인" },
    comparator: "==",
    formula_id: null,
    quote: "Clause 7.1 The supporting evidence for the exception shall be supplied by the operator.",
    supersedes_id: rid(5),
    evidence: [
      {
        kind: "clause",
        evidence_id: "clause:mock:B",
        document_title: "VL_누락증빙.pdf",
        version_label: "v1",
        clause_no: "B",
        excerpt: "Clause 7.1 The supporting evidence for the exception shall be supplied by the operator.",
        translation_status: "check_failed",
        translation_ko: "이 항목의 예외는 별도 증빙으로 확인한다.",
        page: 1,
        bbox: null,
        page_image_url: null,
        source_url: "https://example.test/mock-source",
      },
    ],
  }),
  rule(3, {
    status: "needs_human",
    slot_key: "AV-03",
    metric: "변경·유예 교차참조",
    formula_id: null,
    quote: "Cláusula 4.3 La disponibilidad mínima será confirmada por el operador.",
    interpretations: [
      { label: "해석 1", description: "유예 기간에는 기준값을 적용하지 않는다." },
      { label: "해석 2", description: "유예 기간에도 기준값을 그대로 적용한다." },
    ],
  }),
  rule(4, {
    status: "run_approved",
    slot_key: "AV-04",
    author: "user",
    metric: "상업운전개시일",
    comparator: "==",
    threshold: { value: "2030-05-16" },
    formula_id: null,
    approvals: [{ approved_by: USER_OPERATOR, approved_at: "2030-10-02T09:00:00Z", run_id: RUN.id, revoked_reason: null }],
  }),
  rule(5, {
    status: "human_revised",
    slot_key: "AV-05",
    author: "user:mock-reviewer",
    metric: "보고 기한",
    comparator: "<=",
    threshold: { value: 10, unit: "일" },
    formula_id: "report_days_v1",
    deductions: [{ name: "공휴일", days: 2 }],
    approvals: [{ approved_by: USER_REVIEWER, approved_at: "2030-07-01T09:00:00Z", run_id: null, revoked_reason: "사유: 기준일 재확인" }],
  }),
];

// Newest per slot (created order = array order), ordered by slot_key then id like GET /projects/{pid}/rules.
export function latestRules(pid: string): RuleVersionDetail[] {
  const newest = new Map<string, RuleVersionDetail>();
  for (const r of RULES.filter((x) => x.project_id === pid)) newest.set(r.slot_key, r);
  return [...newest.values()].sort((a, b) => a.slot_key.localeCompare(b.slot_key) || a.id.localeCompare(b.id));
}

// Older mapping of the same metric, kept so the list shows only the newest one per metric (D-46).
const OLD_MAPPING: MappingOut = { id: "b0000000-0000-4000-8000-000000000009", project_id: PID_VL, metric: "가용률", sheet: "VL_모델 Inputs", cell: "B1", status: "approved", definition_note: "이전 위치", is_mock: true };
export const MAPPINGS_ALL: MappingOut[] = [OLD_MAPPING];
export const MAPPINGS: MappingOut[] = [
  { id: "b0000000-0000-4000-8000-000000000001", project_id: PID_VL, metric: "가용률", sheet: "VL_모델 Inputs", cell: "B2", status: "proposed", definition_note: "모델 가정 위치입니다.", is_mock: true, value: "89", unit: "%", consistency: { result: "mismatch", model_value: 89, contract_value: 87 }, consistency_run_id: RUN.id },
  { id: "b0000000-0000-4000-8000-000000000002", project_id: PID_VL, metric: "보고 기한", sheet: "VL_모델 Inputs", cell: "B5", status: "approved", definition_note: null, is_mock: true, value: "10", unit: "일", consistency: { result: "match", model_value: 10, contract_value: 10 }, consistency_run_id: RUN.id },
  { id: "b0000000-0000-4000-8000-000000000003", project_id: PID_VL, metric: "정전 시간", sheet: "VL_모델 Outages", cell: "C9", status: "run_approved", definition_note: "이 실행에만 쓰는 위치", is_mock: true },
];
MAPPINGS_ALL.push(...MAPPINGS);

// Server side of MappingDetail.used_by: newest rule per slot that judges this metric or reads it as an input (F-06).
export function mappingUsedBy(m: MappingOut): NonNullable<MappingDetail["used_by"]> {
  return latestRules(m.project_id)
    .filter((r) => r.metric === m.metric || (r.input_refs ?? []).includes(m.metric))
    .map((r) => ({
      rule_version_id: r.id,
      slot_key: r.slot_key,
      status: r.status,
      metric: r.metric,
      comparator: r.comparator,
      threshold: r.threshold,
      formula_id: r.formula_id ?? null,
      // The rule list does not carry the run that proposed a rule; the mock run stands in for it.
      run_id: RUN.id,
      basis: (r.evidence ?? []).flatMap((e) => (e.kind === "clause" ? [{ evidence_id: e.evidence_id, document_title: e.document_title, clause_no: e.clause_no }] : [])),
    }));
}

export function latestMappings(pid: string): MappingOut[] {
  const newest = new Map<string, MappingOut>();
  for (const m of MAPPINGS_ALL.filter((x) => x.project_id === pid)) newest.set(m.metric, m);
  return [...newest.values()];
}

// Detail extras per mapping id (screen 19): the cell value, its row label and the cell's own formula.
export const MAPPING_DETAILS: Record<string, Pick<MappingDetail, "row_label" | "value" | "unit" | "formula" | "formula_refs" | "approvals" | "document_version_id">> = {
  "b0000000-0000-4000-8000-000000000001": { row_label: "가용률", value: "89", unit: "%", formula: null, formula_refs: [], approvals: [], document_version_id: "40000000-0000-4000-8000-000000000002" },
  "b0000000-0000-4000-8000-000000000002": {
    row_label: "보고 기한",
    value: "10",
    unit: "일",
    formula: "=Inputs!B3+Inputs!B4",
    formula_refs: [
      { sheet: "VL_모델 Inputs", cell: "B3", row_label: "기본 기한", value: "8", unit: "일", resolved: true },
      { sheet: "VL_모델 Inputs", cell: "B4", row_label: null, value: null, unit: null, resolved: false },
    ],
    approvals: [{ approved_by: USER_REVIEWER, approved_at: "2030-07-01T09:00:00Z", run_id: null, revoked_reason: null }],
    document_version_id: "40000000-0000-4000-8000-000000000002",
  },
  "b0000000-0000-4000-8000-000000000003": { row_label: "정전 시간", value: "12.5", unit: "h", formula: null, formula_refs: [], approvals: [{ approved_by: USER_OPERATOR, approved_at: "2030-10-02T09:00:00Z", run_id: RUN.id, revoked_reason: null }], document_version_id: "40000000-0000-4000-8000-000000000002" },
};
