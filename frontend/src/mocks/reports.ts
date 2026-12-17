import type { components } from "@covlens/contracts";
import { PID_AT, PID_VL, PROJECTS } from "./data";
import { RID_R1, RID_R2 } from "./findings";
import { peekRun } from "./runs";

type ReportListItem = components["schemas"]["ReportListItem"];
type Publication = components["schemas"]["Publication"];
type ProjectRef = components["schemas"]["ProjectRef"];
type ReportSection = components["schemas"]["ReportSection"];
type PublicationMarket = components["schemas"]["PublicationMarket"];

// The market summary kept in the bundle (D-45): reference context, never a verdict input.
const MARKET_EXAMPLE: PublicationMarket[] = [
  {
    provider: "elexon",
    indicator: "MID",
    period_start: "2030-04-01T00:00:00Z",
    period_end: "2030-07-01T00:00:00Z",
    summary: { indicator: "MID", days_expected: 91, days_covered: 90, days_missing: 1, series: { APXMIDP: { count: 4320, min: "38.10", max: "92.75", mean: "61.40" }, N2EXMIDP: { count: 4320, min: "1038.10", max: "1092.75", mean: "1061.40" } } },
    attribution: "Contains BMRS data © Elexon Limited copyright and database right 2030.",
  },
];

export const PUB_VL1 = "70000000-0000-4000-8000-000000000001";
export const PUB_AT1 = "70000000-0000-4000-8000-000000000002";
export const PUB_AT2 = "70000000-0000-4000-8000-000000000003";
const RID_AT1 = "90000000-0000-4000-8000-0000000000e1";
const RID_AT2 = "90000000-0000-4000-8000-0000000000e2";

const ref = (pid: string): ProjectRef => {
  const p = PROJECTS.find((x) => x.id === pid);
  if (!p) throw new Error(`unknown mock project ${pid}`);
  return { id: p.id, code: p.code, name: p.name };
};
const s = (text: string) => ({ text, evidence: [] });
const section = (key: string, title: string, lines: string[]): ReportSection => ({ key, title, sentences: lines.map(s) });

type Entry = { item: ReportListItem; pub: Publication };

function entry(o: { market?: PublicationMarket[] | null; id: string; pid: string; rid: string; run_no: string; version: number; period: string; ref_date: string; at: string; reason: ReportListItem["reason"]; prev?: { id: string; version: number }; superseded?: boolean; body: ReportSection[] }): Entry {
  const project = ref(o.pid);
  return {
    item: { publication_id: o.id, project_id: o.pid, run_id: o.rid, run_no: o.run_no, version: o.version, published: true, published_at: o.at, updated_at: o.at, project, period_label: o.period, reason: o.reason, published_by_name: "박검토", superseded: o.superseded ?? false },
    pub: {
      id: o.id,
      run_id: o.rid,
      version: o.version,
      published_by: "00000000-0000-4000-8000-000000000002",
      published_at: o.at,
      verdict_table: [
        { id: `${o.id}-1`, item_key: "availability", title: "가용률", verdict: "suspected_breach", reason_codes: [], flags: ["pending_approval", "human_check"] },
        { id: `${o.id}-2`, item_key: "cumulative_outage", title: "누적 정전", verdict: "normal", reason_codes: [], flags: [] },
      ],
      cause_report: o.body,
      watchlist: [{ finding_id: "30000000-0000-4000-8000-000000000001", title: "가용률", verdict: "caution", reason: "가용률이 기준에 근접합니다", recheck_date: "2030-09-30" },
        { finding_id: "30000000-0000-4000-8000-000000000002", title: "누적 정전", verdict: "caution", reason: "caution: MARGIN_BELOW_THRESHOLD, INTERPRETATION_UNRESOLVED", recheck_date: null },
        { finding_id: "30000000-0000-4000-8000-000000000003", title: "보고 기한", verdict: "undeterminable", reason: "undeterminable: NO_EVIDENCE", recheck_date: null },
      ],
      questionnaire: ["정전 기록의 제외 사유를 확인할 수 있는 자료가 있습니까?"],
      review_comment: "근거 확인함",
      project,
      run_no: o.run_no,
      period_label: o.period,
      reference_date: o.ref_date,
      published_by_name: "박검토",
      previous_publication_id: o.prev?.id ?? null,
      previous_version: o.prev?.version ?? null,
      market: o.market === undefined ? [] : o.market,
    },
  };
}

function seed(): Entry[] {
  return [
    entry({
      id: PUB_VL1, pid: PID_VL, rid: RID_R1, run_no: "VL-001-R1", version: 1, period: "2030/31 1분기", ref_date: "2030-06-30", at: "2030-07-14T07:40:00Z", reason: "quarter_close", market: MARKET_EXAMPLE,
      body: [
        section("result", "약정 점검 결과", ["가용률 88% - 위반 의심 (기준 89% 미달, 여유 -1%p)", "누적 정전 84,000 MWh - 정상 (연말까지 남은 정전 2,370,480 MWh)"]),
        section("next", "다음 테스트", ["2030/31 2분기 마감 · 최소 가용률 · 수입 상한 2030-09-30"]),
      ],
    }),
    entry({
      id: PUB_AT2, pid: PID_AT, rid: RID_AT2, run_no: "AT-001-R2", version: 2, period: "2017 금융종결", ref_date: "2017-11-30", at: "2017-12-11T06:00:00Z", reason: "correction", market: null, prev: { id: PUB_AT1, version: 1 },
      body: [section("result", "약정 점검 결과", ["준공 확인 - 정상 (확인서 사본 접수)", "부채상환비율 1.32 - 정상 (기준 1.20)"])],
    }),
    entry({
      id: PUB_AT1, pid: PID_AT, rid: RID_AT1, run_no: "AT-001-R1", version: 1, period: "2017 금융종결", ref_date: "2017-11-30", at: "2017-12-04T06:00:00Z", reason: "quarter_close", superseded: true,
      body: [section("result", "약정 점검 결과", ["준공 확인 - 판단 불가 (확인서 미접수)", "부채상환비율 1.32 - 정상 (기준 1.20)"])],
    }),
  ];
}

let published = seed();

export function resetReports(): void {
  published = seed();
}

// Runs at the publish gate show as draft rows (wireframe v3 repList: 「초안」 until the reviewer publishes).
function draftRows(): ReportListItem[] {
  return [RID_R2, RID_R1]
    .map((rid) => peekRun(rid))
    .filter((r) => r !== undefined && r.status === "waiting_publish" && !published.some((e) => e.item.run_id === r.id))
    .map((r) => ({ publication_id: null, project_id: r!.project.id, run_id: r!.id, run_no: r!.run_no, version: null, published: false, published_at: null, updated_at: r!.updated_at, project: r!.project, period_label: r!.period_label ?? null, reason: "quarter_close", published_by_name: null, superseded: false }));
}

export function reportsFor(projectId: string | null, publishedOnly: boolean | null = null): ReportListItem[] {
  const all = [...draftRows(), ...published.map((e) => e.item)];
  return all.filter((r) => (projectId === null || r.project_id === projectId) && (publishedOnly === null || r.published === publishedOnly));
}

export function publicationOf(id: string): Publication | undefined {
  return published.find((e) => e.pub.id === id)?.pub;
}

// The mock publish (handlers :publish) issues v1 of the run's report from its draft sections.
export function addPublication(rid: string, body: ReportSection[], by: string): void {
  const run = peekRun(rid);
  if (!run) return;
  const id = `70000000-0000-4000-8000-1${String(published.length).padStart(11, "0")}`;
  const at = new Date().toISOString();
  published.unshift(
    entry({ id, pid: run.project.id, rid, run_no: run.run_no, version: 1, period: run.period_label ?? `${run.period.start} ~ ${run.period.end}`, ref_date: run.reference_date, at, reason: "quarter_close", body }),
  );
  const e = published[0];
  if (e) {
    e.item.published_by_name = by;
    e.pub.published_by_name = by;
  }
}
