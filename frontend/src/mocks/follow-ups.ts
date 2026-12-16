import type { components } from "@covlens/contracts";
import { PID_AT, PID_VL, PROJECTS } from "./data";
import { clauseEvidence, clauseNoImage, RID_R1 } from "./findings";

type FollowUpDetail = components["schemas"]["FollowUpDetail"];
type FollowUpRow = components["schemas"]["FollowUpRow"];
type FollowUpPatch = components["schemas"]["FollowUpPatch"];
type ProjectRef = components["schemas"]["ProjectRef"];

export const FUID_OPEN = "c0000000-0000-4000-8000-000000000001";
export const FUID_DONE = "c0000000-0000-4000-8000-000000000002";
// The mock clock: overdue is judged against this date, as the server would against its own today.
const TODAY = "2030-10-01";
const NOW = "2030-10-01T00:00:00Z";
const RID_AT = "90000000-0000-4000-8000-0000000000e1";

const ref = (pid: string): ProjectRef => {
  const p = PROJECTS.find((x) => x.id === pid);
  if (!p) throw new Error(`unknown mock project ${pid}`);
  return { id: p.id, code: p.code, name: p.name };
};

// Same follow-up as the dashboard's first decision (mocks/dashboard.ts), plus a closed one on the other asset.
function seed(): FollowUpDetail[] {
  return [
    {
      id: FUID_OPEN,
      project: ref(PID_VL),
      run_id: RID_R1,
      run_no: "VL-001-R1",
      period_label: "2030/31 1분기",
      report_version: 1,
      title: "운영사에 보호계전기 오동작 재발 방지 조치 결과 받기",
      owner: "자산운용팀",
      due_date: "2030-09-30",
      status: "open",
      overdue: false,
      closed_at: null,
      publication_id: "d0000000-0000-4000-8000-000000000001",
      published_at: "2030-07-14T07:40:00Z",
      source: "cause_edited",
      linked: false,
      findings: [
        { title: "가용률", verdict: "suspected_breach", note: "계약 기준과 모델 가정 불일치" },
        { title: "제외 정전 승인", verdict: "undeterminable", note: "승인 증빙의 적용 범위를 확인해야 합니다." },
      ],
      cause_status: "원인 미확정",
      cause_note: "원인을 확인할 자료가 부족합니다.",
      hypotheses: [{ text: "계획 정비·고장 정전", outcome: "uncertain", evidence: [] }],
      evidence: [clauseEvidence, clauseNoImage],
      review_comment: "정전 기록과 승인 증빙을 받은 뒤 다음 분기에 다시 봅니다.",
      log: [],
    },
    {
      id: FUID_DONE,
      project: ref(PID_AT),
      run_id: RID_AT,
      run_no: "AT-001-R1",
      period_label: "2017 금융종결",
      report_version: 1,
      title: "대주단에 준공 확인서 사본 보내기",
      owner: "투자관리팀",
      due_date: "2017-12-20",
      status: "done",
      overdue: false,
      closed_at: "2017-12-18T02:00:00Z",
      publication_id: "d0000000-0000-4000-8000-000000000002",
      published_at: "2017-12-04T06:00:00Z",
      source: "manual",
      linked: false,
      findings: [],
      cause_status: null,
      cause_note: null,
      hypotheses: [],
      evidence: [],
      review_comment: null,
      log: [{ at: "2017-12-18T02:00:00Z", actor: "박검토", text: "끝냄 · 대주단에 사본 전달, 수신 확인" }],
    },
  ];
}

let items = seed();

export function resetFollowUps(): void {
  items = seed();
}

const withOverdue = (f: FollowUpDetail): FollowUpDetail => ({ ...f, overdue: f.status === "open" && f.due_date != null && f.due_date < TODAY });

const toRow = (f: FollowUpDetail): FollowUpRow => {
  const d = withOverdue(f);
  return { id: d.id, project: d.project, run_id: d.run_id, run_no: d.run_no, period_label: d.period_label, report_version: d.report_version, title: d.title, owner: d.owner, due_date: d.due_date, status: d.status, overdue: d.overdue, closed_at: d.closed_at };
};

export function listFollowUps(q: { status: string | null; overdue: string | null; project_id: string | null }): FollowUpRow[] {
  return items
    .map(toRow)
    .filter((f) => (!q.status || f.status === q.status) && (q.overdue == null || String(f.overdue) === q.overdue) && (!q.project_id || f.project.id === q.project_id));
}

export function followUpOf(id: string): FollowUpDetail | undefined {
  const f = items.find((x) => x.id === id);
  return f ? withOverdue(f) : undefined;
}

export function patchFollowUp(id: string, body: FollowUpPatch, actor: string): FollowUpDetail | undefined {
  const f = items.find((x) => x.id === id);
  if (!f) return undefined;
  const log = [...(f.log ?? [])];
  const entry = (text: string) => log.unshift({ at: NOW, actor, text });
  for (const k of ["owner", "due_date"] as const) {
    if (k in body && (body[k] ?? null) !== (f[k] ?? null)) {
      entry(`${k === "owner" ? "담당" : "기한"} ${f[k] ?? "미정"} → ${body[k] ?? "미정"}`);
      Object.assign(f, { [k]: body[k] ?? null });
    }
  }
  if (body.status === "done") {
    entry(`끝냄 · ${body.note ?? ""}`);
    Object.assign(f, { status: "done", closed_at: NOW });
  } else if (body.status === "open" && f.status === "done") {
    entry("다시 엶");
    Object.assign(f, { status: "open", closed_at: null });
  } else if (body.note) {
    entry(body.note);
  }
  f.log = log;
  return withOverdue(f);
}

type RunSummary = components["schemas"]["RunSummary"];
type PublishRequest = components["schemas"]["PublishRequest"];

// Publishing a run turns its follow-up rows into queue items, as the publish node would (screen 46 → 51).
export function addPublishedFollowUps(run: RunSummary, body: PublishRequest): void {
  const version = 1;
  (body.follow_ups ?? []).forEach((a, i) => {
    items.unshift({
      id: `c1000000-0000-4000-8000-${String(items.length + i + 1).padStart(12, "0")}`,
      project: { id: run.project.id, code: run.project.code, name: run.project.name },
      run_id: run.id,
      run_no: run.run_no,
      period_label: run.period_label ?? `${run.period.start} ~ ${run.period.end}`,
      report_version: version,
      title: a.item,
      owner: a.owner ?? null,
      due_date: a.due ?? null,
      status: "open",
      overdue: false,
      closed_at: null,
      publication_id: null,
      published_at: NOW,
      source: "manual",
      linked: false,
      findings: [],
      cause_status: null,
      cause_note: null,
      hypotheses: [],
      evidence: [],
      review_comment: body.comment ?? null,
      log: [],
    });
  });
}
