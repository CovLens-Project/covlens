import type { components } from "@covlens/contracts";
import { PID_AT, PID_VL } from "./data";
import { RID_R1, RID_R2 } from "./findings";

type AlertPolicyOut = components["schemas"]["AlertPolicyOut"];
type ActualsResponse = components["schemas"]["ActualsResponse"];
type ActualPoint = components["schemas"]["ActualPoint"];
type CoverageResponse = components["schemas"]["CoverageResponse"];
type MarketSnapshotOut = components["schemas"]["MarketSnapshotOut"];

// Invented policy values in the shape of GET /projects/{pid}/alert-policy (screen 20).
export function alertPolicyFor(pid: string): AlertPolicyOut | undefined {
  if (pid === PID_VL) {
    return {
      project_id: PID_VL,
      config_key: "viking_link",
      is_mock: true,
      margin_caution_ratio: "0.05",
      material_deviation_ratio: "0.10",
      market_indicators: ["MID", "SYSTEM_PRICES"],
      factor_tree: [{ metric: "가용률", decompose_by: "정전 사유", residual_threshold_ratio: "0.02" }],
      cause_dictionary: [
        { key: "planned_outage", name_ko: "계획 정전" },
        { key: "forced_outage", name_ko: "고장 정전" },
      ],
    };
  }
  // A generic asset: no ratios, nothing to decompose (the null cells show as "not applicable").
  if (pid === PID_AT) {
    return { project_id: PID_AT, config_key: "generic", is_mock: true, margin_caution_ratio: null, material_deviation_ratio: null, market_indicators: [], factor_tree: [], cause_dictionary: [] };
  }
  return undefined;
}

const DVID = "40000000-0000-4000-8000-000000000003";

function dailySeries(metric: string, unit: string, days: number, base: number): ActualPoint[] {
  return Array.from({ length: days }, (_, i) => {
    const d = new Date(Date.UTC(2030, 3, 1 + i));
    return { document_version_id: DVID, metric, ts: d.toISOString(), value: String(base + (i % 5)), unit, flags: null };
  });
}

// ~180 daily points for availability so the "many points" case is reachable; outages are two records.
export function actualsSeriesFor(pid: string, q: { metric: string | null; from: string | null; to: string | null }): Pick<ActualsResponse, "series" | "outages"> {
  if (pid !== PID_VL) return { series: [], outages: [] };
  const all = [...dailySeries("availability", "%", 180, 86), ...dailySeries("outage_hours", "h", 6, 2)];
  const series = all.filter((p) => (q.metric === null || p.metric === q.metric) && (q.from === null || p.ts.slice(0, 10) >= q.from) && (q.to === null || p.ts.slice(0, 10) <= q.to));
  const outages = [
    { id: "c0000000-0000-4000-8000-000000000001", document_version_id: DVID, outage_id: "OUT-001", start_ts: "2030-05-02T08:00:00Z", end_ts: "2030-05-02T20:00:00Z", energy_mwh: "540.5", notice_doc_version_id: DVID, approval_doc_version_id: null },
    { id: "c0000000-0000-4000-8000-000000000002", document_version_id: DVID, outage_id: "OUT-002", start_ts: "2030-06-11T00:00:00Z", end_ts: "2030-06-11T06:00:00Z", energy_mwh: null, notice_doc_version_id: null, approval_doc_version_id: null },
  ].filter((o) => (q.from === null || o.start_ts.slice(0, 10) >= q.from) && (q.to === null || o.start_ts.slice(0, 10) <= q.to));
  return { series, outages };
}

// What the server returns for bucket=month (D-58): per metric and UTC month, decimal strings. The mock series are whole numbers, so sum is exact.
export function actualsBucketsFor(pid: string, q: { metric: string | null; from: string | null; to: string | null }): NonNullable<ActualsResponse["buckets"]> {
  const series = actualsSeriesFor(pid, q).series ?? [];
  const groups = new Map<string, ActualPoint[]>();
  for (const p of series) groups.set(`${p.metric}|${p.ts.slice(0, 7)}`, [...(groups.get(`${p.metric}|${p.ts.slice(0, 7)}`) ?? []), p]);
  return [...groups].map(([key, pts]) => {
    const values = pts.map((p) => Number(p.value));
    const sum = values.reduce((a, b) => a + b, 0);
    return {
      metric: pts[0]!.metric,
      month: key.split("|")[1]!,
      unit: pts[0]!.unit ?? null,
      count: pts.length,
      sum: String(sum),
      mean: (sum / pts.length).toFixed(4),
      min: String(Math.min(...values)),
      max: String(Math.max(...values)),
    };
  });
}

export function coverageFor(rid: string): CoverageResponse | undefined {
  if (rid !== RID_R2 && rid !== RID_R1) return undefined;
  return {
    run_id: rid,
    input_set_id: rid === RID_R2 ? "a0000000-0000-4000-8000-0000000000f2" : "a0000000-0000-4000-8000-0000000000f1",
    slot_template_version: "v1",
    created_at: "2030-07-01T09:00:00Z",
    types: [
      { clause_type: "interconnector_availability", always_extract: true, labelled_clauses: 4, has_rule: true, missing: false, confirmed_absent: false, slots: [{ slot_key: "availability_minimum", status: "needs_human", reason: null, rule_version_id: "a0000000-0000-4000-8000-000000000001" }] },
      { clause_type: "reporting_obligation", always_extract: false, labelled_clauses: 2, has_rule: true, missing: false, confirmed_absent: false, slots: [] },
      { clause_type: "change_in_law", always_extract: false, labelled_clauses: 0, has_rule: false, missing: true, confirmed_absent: false, slots: [{ slot_key: "change_in_law", status: "missing", reason: "no_evidence", rule_version_id: null }] },
      { clause_type: "termination_event", always_extract: false, labelled_clauses: 0, has_rule: false, missing: false, confirmed_absent: true, slots: [{ slot_key: "cod_termination_right", status: "needs_human", reason: "reference_only", rule_version_id: null }] },
    ],
  };
}

export function marketFor(rid: string): MarketSnapshotOut[] {
  if (rid !== RID_R2) return [];
  return [
    {
      id: "d0000000-0000-4000-8000-000000000001",
      provider: "elexon",
      indicator: "MID",
      period_start: "2030-04-01T00:00:00Z",
      period_end: "2030-07-01T00:00:00Z",
      summary: { indicator: "MID", days_expected: 91, days_covered: 90, days_missing: 1, series: { APXMIDP: { count: 4320, min: "38.10", max: "92.75", mean: "61.40" } } },
      attribution: "Contains BMRS data © Elexon Limited copyright and database right 2030.",
      fetched_at: "2030-07-01T09:00:00Z",
    },
  ];
}
