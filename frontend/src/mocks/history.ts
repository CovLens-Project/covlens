import type { components } from "@covlens/contracts";
import { PID_AT, PID_VL } from "./data";
import { RID_R1, RID_R2 } from "./findings";

type HistoryItem = components["schemas"]["HistoryItem"];
type HistoryKind = components["schemas"]["HistoryKind"];

const REVIEWER = "00000000-0000-4000-8000-000000000002";
const OPERATOR = "00000000-0000-4000-8000-000000000001";

type Seed = [at: string, kind: HistoryKind, pid: string, who: "agent" | "reviewer" | "operator", summary: string, rid?: string, run_no?: string];

// Audit feed of both assets across quarters, newest first; enough rows for two pages of 20.
const SEED: Seed[] = [
  ["2030-07-14T07:40:00Z", "decision", PID_VL, "reviewer", "보고서 발행 v1", RID_R1, "VL-001-R1"],
  ["2030-07-10T05:02:00Z", "run", PID_VL, "agent", "약정 점검 완료 (VL-001-R2)", RID_R2, "VL-001-R2"],
  ["2030-07-10T04:40:00Z", "run", PID_VL, "operator", "점검 다시 실행 접수 (VL-001-R2) · 보정 자료", RID_R2, "VL-001-R2"],
  ["2030-07-09T08:12:00Z", "decision", PID_VL, "reviewer", "검토 결정: 해석 A 승인", RID_R1, "VL-001-R1"],
  ["2030-07-02T02:30:00Z", "run", PID_VL, "agent", "약정 점검 완료 (VL-001-R1)", RID_R1, "VL-001-R1"],
  ["2030-07-01T09:00:00Z", "run", PID_VL, "operator", "분기 점검 접수 (VL-001-R1) · 분기 마감", RID_R1, "VL-001-R1"],
  ["2030-06-28T06:20:00Z", "rule", PID_VL, "reviewer", "규칙 VL-AV-02 수정"],
  ["2030-06-25T01:10:00Z", "data", PID_VL, "operator", "운영 실적 등록 · VL_운영기록.csv"],
  ["2030-06-21T04:00:00Z", "data", PID_VL, "agent", "문서 분석 완료 · 처리 완료 2건"],
  ["2030-06-18T03:00:00Z", "rule", PID_VL, "reviewer", "규칙 VL-AV-01 승인"],
  ["2030-06-12T02:00:00Z", "data", PID_VL, "reviewer", "모델 셀 매핑 승인"],
  ["2030-06-08T01:00:00Z", "data", PID_VL, "agent", "시장 데이터 수집"],
  ["2030-05-30T06:00:00Z", "data", PID_VL, "operator", "재무모델 등록 · VL_모델.xlsx"],
  ["2030-05-28T06:00:00Z", "data", PID_VL, "operator", "계약서 등록 · VL_조건서.pdf"],
  ["2030-05-20T00:30:00Z", "data", PID_AT, "agent", "문서 분석 완료 · 처리 완료 3건"],
  ["2030-05-18T00:30:00Z", "rule", PID_AT, "agent", "계약 조건 추출 · 8개"],
  ["2030-05-15T00:30:00Z", "data", PID_AT, "operator", "자산 설정 수정 · 점검 주기"],
  ["2017-12-11T06:00:00Z", "decision", PID_AT, "reviewer", "보고서 발행 v2 · 보정 자료 반영"],
  ["2017-12-10T02:00:00Z", "run", PID_AT, "agent", "약정 점검 완료 (AT-001-R2)"],
  ["2017-12-04T06:00:00Z", "decision", PID_AT, "reviewer", "보고서 발행 v1"],
  ["2017-11-30T02:00:00Z", "run", PID_AT, "agent", "약정 점검 완료 (AT-001-R1)"],
  ["2017-11-28T01:30:00Z", "run", PID_AT, "operator", "분기 점검 접수 (AT-001-R1)"],
];

const NAMES = { agent: null, reviewer: "박검토", operator: "김운용" } as const;
const IDS = { agent: "agent", reviewer: REVIEWER, operator: OPERATOR } as const;

export function historyFor(projectId: string | null): HistoryItem[] {
  return SEED.filter(([, , pid]) => projectId === null || pid === projectId).map(([at, kind, pid, who, summary, rid, run_no]) => ({
    at,
    kind,
    project_id: pid,
    actor: IDS[who],
    actor_name: NAMES[who],
    summary,
    run_id: rid ?? null,
    run_no: run_no ?? null,
    rule_version_label: pid === PID_VL ? "규칙 v1" : "규칙 v2",
  }));
}
