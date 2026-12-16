import type { components } from "@covlens/contracts";

type ProjectSummary = components["schemas"]["ProjectSummary"];
type ProjectDetail = components["schemas"]["ProjectDetail"];
type DocumentDetail = components["schemas"]["DocumentDetail"];
type DocumentVersionOut = components["schemas"]["DocumentVersionOut"];
type ClauseOut = components["schemas"]["ClauseOut"];

// Invented names and sentences only: nothing here comes from real contracts (CLAUDE.md rule 2).
export const PID_VL = "10000000-0000-4000-8000-0000000000a1";
export const PID_AT = "10000000-0000-4000-8000-0000000000a2";
export const PID_EMPTY = "10000000-0000-4000-8000-0000000000a3";

const RUN = {
  id: "20000000-0000-4000-8000-000000000001",
  run_no: "MOCK-RUN-2030Q3",
  mode: "mock",
  status: "waiting_review",
  is_mock: true,
  period_start: "2030-07-01",
  period_end: "2030-09-30",
  updated_at: "2030-10-01T09:00:00Z",
} as const satisfies NonNullable<ProjectSummary["latest_run"]>;

export const PROJECTS = [
  { id: PID_VL, code: "MOCK-VL", name: "모의 Viking Link", language: "en", latest_run: RUN },
  { id: PID_AT, code: "MOCK-AT", name: "모의 AT Solar", language: "es", latest_run: null },
] as const satisfies readonly ProjectSummary[];

export function projectDetail(p: ProjectSummary): ProjectDetail {
  return { ...p, auto_publish: false, document_count: p.id === PID_VL ? 4 : 0 };
}

function version(id: string, documentId: string, over: Partial<DocumentVersionOut> = {}): DocumentVersionOut {
  return {
    id,
    document_id: documentId,
    version_label: "모의 v1",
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
  doc(DID_CONTRACT, "contract", "계약·규제", "모의_VL_조건서.pdf", version(VID_CONTRACT, DID_CONTRACT)),
  doc(
    DID_MODEL,
    "model",
    "재무모델",
    "모의_VL_모델.xlsx",
    version("40000000-0000-4000-8000-000000000002", DID_MODEL, { mime: "application/vnd.ms-excel" }),
  ),
  doc(
    DID_ACTUALS,
    "actuals",
    "운영실적",
    "모의_VL_운영기록.csv",
    version("40000000-0000-4000-8000-000000000003", DID_ACTUALS, { mime: "text/csv" }),
  ),
  doc(
    DID_FAILED,
    "reference",
    "기술실사",
    "모의_VL_누락증빙.pdf",
    version(VID_FAILED, DID_FAILED, { ingest_status: "failed", redistributable: false, text_extractable: false }),
    { ingest_failures: [{ version_id: VID_FAILED, message: "mock extraction failed: unreadable file", attempts: 3 }] },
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
    heading: "모의 조건 A",
    excerpt: "Mock clause A. Minimum availability for the sample quarter is 87%.",
    labels: ["availability"],
    translation: { status: "done", text_ko: "시연 조건 A에서 해당 분기의 가용률은 87% 이상이다.", check_notes: [] },
  }),
  clause("B", {
    heading: "모의 조건 B",
    excerpt: "Mock clause B. The supporting evidence was not supplied.",
    needs_source_check: true,
    refs: [{ to_clause_no: "Z9", kind: "cross_ref", broken: true, mismatch: false, check_note: null, suggested_target: "A" }],
    translation: { status: "check_failed", text_ko: "이 항목의 예외는 별도 증빙으로 확인한다.", check_notes: ["mock check: number mismatch"] },
  }),
  clause("C", {
    heading: "모의 조건 C",
    excerpt: "Mock clause C. Cláusula de ejemplo sobre la disponibilidad mínima.",
    page_from: 2,
    page_to: 3,
    refs: [{ to_clause_no: "A", kind: "definition", broken: false, mismatch: true, check_note: null, suggested_target: null }],
    translation: { status: "pending", text_ko: null, check_notes: [] },
  }),
  clause("D", {
    heading: "모의 조건 D",
    excerpt: "Mock clause D. Reporting is due within ten days.",
    page_from: null,
    page_to: null,
    translation: { status: "failed", text_ko: null, check_notes: [] },
  }),
];
