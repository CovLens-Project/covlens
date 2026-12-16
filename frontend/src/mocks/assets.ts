import type { components } from "@covlens/contracts";
import { DID_ACTUALS, PID_AT, PID_VL } from "./data";
import { RID_R1, RID_R2 } from "./findings";
import { readRun } from "./runs";

type RunSummary = components["schemas"]["RunSummary"];
type ReportListItem = components["schemas"]["ReportListItem"];
type ActualSnapshot = components["schemas"]["ActualSnapshot"];

const PERIOD_LABEL: Record<string, string> = { [RID_R1]: "2030/31 1분기", [RID_R2]: "2030/31 1분기" };

export function runSummary(rid: string): RunSummary {
  const run = readRun(rid);
  if (!run) throw new Error(`unknown mock run ${rid}`);
  const { id, run_no, project, period, reference_date, status, current_node, counts, created_at, updated_at } = run;
  return { id, run_no, project, period, reference_date, status, current_node, counts, created_at, updated_at, period_label: PERIOD_LABEL[rid] ?? null };
}

// Newest first, as the asset history tab lists them.
export function runsFor(projectId: string | null): RunSummary[] {
  const all = [runSummary(RID_R2), runSummary(RID_R1)];
  return projectId === null ? all : all.filter((r) => r.project.id === projectId);
}

export function reportsFor(projectId: string | null): ReportListItem[] {
  const r1 = runSummary(RID_R1);
  const all: ReportListItem[] = [
    {
      publication_id: "70000000-0000-4000-8000-000000000001",
      project_id: r1.project.id,
      run_id: r1.id,
      run_no: r1.run_no,
      version: 1,
      published: true,
      published_at: "2030-07-03T07:40:00Z",
      updated_at: "2030-07-03T07:40:00Z",
    },
  ];
  return projectId === null ? all : all.filter((r) => r.project_id === projectId);
}

export function actualsFor(projectId: string): ActualSnapshot[] {
  if (projectId !== PID_VL) return [];
  return [
    { id: "80000000-0000-4000-8000-000000000001", title: "분기 가용률·정전 기록", period_label: "2030/31 (4월~이듬해 3월)", nature: "actual", version: "v1", unit: "MWh · %", validation: "누락·중복 없음", document_id: DID_ACTUALS },
    { id: "80000000-0000-4000-8000-000000000002", title: "분기 평가수입 보고", period_label: "2030/31 1~2분기", nature: "actual", version: "v1", unit: "£m (명목)", validation: "2분기 모두 있음", document_id: null },
    { id: "80000000-0000-4000-8000-000000000003", title: "ONS 물가지수 RPI (CHAW)", period_label: "2030-04 ~ 2030-09", nature: "public_data", version: "v1", unit: "지수 (월)", validation: "6개월 모두 있음", document_id: null },
  ];
}

type DueCheck = components["schemas"]["DueCheck"];

// Contract test periods with no run yet, per asset (wireframe "접수할 점검").
export function dueChecksFor(projectId: string | null): DueCheck[] {
  const all: DueCheck[] = [
    { project: { id: PID_AT, code: "ATS-001", name: "AT Solar" }, period_label: "2030 계약연도", period: { start: "2030-01-01", end: "2030-12-31", tz: "UTC" }, test_date: "2030-12-31" },
    { project: { id: PID_VL, code: "VL-001", name: "Viking Link" }, period_label: "2030/31 2분기", period: { start: "2030-07-01", end: "2030-09-30", tz: "UTC" }, test_date: "2030-09-30" },
    { project: { id: PID_VL, code: "VL-001", name: "Viking Link" }, period_label: "2030/31 연간", period: { start: "2030-04-01", end: "2031-03-31", tz: "UTC" }, test_date: "2031-03-31" },
  ];
  return projectId === null ? all : all.filter((d) => d.project.id === projectId);
}
