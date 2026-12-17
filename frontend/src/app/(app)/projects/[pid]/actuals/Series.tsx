"use client";

import type { components } from "@covlens/contracts";
import { Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { bucketAggregateFor } from "../../../../../lib/actualUnits";
import { fill, formatDateTime, groupDecimal, metricName } from "../../../../../lib/format";
import styles from "../assetTabs.module.css";

type ActualPoint = components["schemas"]["ActualPoint"];
type ActualBucket = components["schemas"]["ActualBucket"];
type OutageOut = components["schemas"]["OutageOut"];

const t = (key: string) => labelFor("projects", key);

// More than this many points are not readable as a table, so the table gives way to the server's monthly buckets (D-58); the chart still draws every point.
export const TABLE_ROW_LIMIT = 24;

const W = 640;
const H = 120;

// The values arrive as decimal strings; they are only parsed to place the line, never shown from the parsed number.
function Line({ metric, points }: { metric: string; points: readonly ActualPoint[] }) {
  const xs = points.map((p) => Date.parse(p.ts));
  const ys = points.map((p) => (p.value === null || p.value === undefined ? Number.NaN : Number(p.value)));
  const valid = ys.filter((y) => Number.isFinite(y));
  if (valid.length === 0) return null;
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const [y0, y1] = [Math.min(...valid), Math.max(...valid)];
  const sx = (x: number) => (x1 === x0 ? W / 2 : ((x - x0) / (x1 - x0)) * W);
  const sy = (y: number) => (y1 === y0 ? H / 2 : H - ((y - y0) / (y1 - y0)) * (H - 8) - 4);
  const path = points
    .map((_, i) => (Number.isFinite(ys[i]) ? `${sx(xs[i]!).toFixed(1)},${sy(ys[i]!).toFixed(1)}` : null))
    .filter((v): v is string => v !== null)
    .join(" ");
  return (
    <svg role="img" aria-label={fill(t("chart_label"), { metric: metricName(metric) })} viewBox={`0 0 ${W} ${H}`} width="100%" height={H} preserveAspectRatio="none" data-testid="series-chart">
      <polyline points={path} fill="none" stroke="currentColor" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

// A date-valued metric (contract_cod, actual_cod) carries its date in flags.date and no number; the value is a calendar date, so no clock time goes with it.
const dateOf = (p: ActualPoint): string | null => (typeof p.flags?.date === "string" ? p.flags.date : null);

function PointsTable({ points }: { points: readonly ActualPoint[] }) {
  const shown = points.slice(-TABLE_ROW_LIMIT);
  const columns: readonly Column<ActualPoint>[] = [
    { key: "ts", header: t("col_ts"), render: (p) => (dateOf(p) !== null ? p.ts.slice(0, 10) : formatDateTime(p.ts)) },
    { key: "value", header: t("col_value"), render: (p) => (p.value ? `${groupDecimal(p.value)}${p.unit ? ` ${p.unit}` : ""}` : (dateOf(p) ?? "-")), align: "right" },
  ];
  return (
    <>
      <Table columns={columns} rows={shown} rowKey={(p) => `${p.metric}-${p.ts}`} emptyText={t("series_empty")} />
      {points.length > shown.length ? <p className={styles.small}>{fill(t("series_shown"), { shown: shown.length })}</p> : null}
    </>
  );
}

// The month figures are the server's strings; the screen only picks sum or mean by unit and groups the digits.
// While the month query is out (or failed) an empty table would claim there are no values, so it says so instead.
export type MonthlyState = { loading: boolean; error: string | null };

function MonthlyTable({ buckets, state }: { buckets: readonly ActualBucket[]; state: MonthlyState }) {
  if (state.error !== null) return <p role="alert">{state.error}</p>;
  if (state.loading) return <p role="status">{t("loading")}</p>;
  const kind = bucketAggregateFor(buckets[0]?.unit);
  const columns: readonly Column<ActualBucket>[] = [
    { key: "month", header: t("col_month"), render: (b) => b.month },
    { key: "count", header: t("col_count"), render: (b) => groupDecimal(String(b.count)), align: "right" },
    {
      key: "value",
      header: t(kind === "sum" ? "col_value_sum" : "col_value_mean"),
      render: (b) => {
        const v = kind === "sum" ? b.sum : b.mean;
        return v ? `${groupDecimal(v)}${b.unit ? ` ${b.unit}` : ""}` : "-";
      },
      align: "right",
    },
  ];
  return (
    <>
      <p className={styles.small}>{t("series_monthly_note")}</p>
      <Table columns={columns} rows={buckets} rowKey={(b) => `${b.metric}-${b.month}`} emptyText={t("series_empty")} />
    </>
  );
}

export function SeriesPanel({
  series,
  buckets,
  monthly = { loading: false, error: null },
}: {
  series: readonly ActualPoint[];
  buckets?: readonly ActualBucket[];
  monthly?: MonthlyState;
}) {
  const byMetric = new Map<string, ActualPoint[]>();
  for (const p of series) byMetric.set(p.metric, [...(byMetric.get(p.metric) ?? []), p]);
  return (
    <section className={styles.panel} aria-label={t("series_title")}>
      <h2>{t("series_title")}</h2>
      {byMetric.size === 0 ? <p className={styles.muted}>{t("series_empty")}</p> : null}
      {[...byMetric].map(([metric, points]) => (
        <div key={metric} data-metric={metric}>
          <h3>
            {metricName(metric)} <small>{fill(t("series_count"), { count: points.length })}</small>
          </h3>
          <Line metric={metric} points={points} />
          {points.length > TABLE_ROW_LIMIT ? <MonthlyTable buckets={(buckets ?? []).filter((b) => b.metric === metric)} state={monthly} /> : <PointsTable points={points} />}
        </div>
      ))}
    </section>
  );
}

export function OutagesPanel({ outages }: { outages: readonly OutageOut[] }) {
  const doc = (id: string | null | undefined) => (id ? t("doc_yes") : t("doc_no"));
  const columns: readonly Column<OutageOut>[] = [
    { key: "id", header: t("col_outage"), render: (o) => o.outage_id },
    { key: "start", header: t("col_start"), render: (o) => formatDateTime(o.start_ts) },
    { key: "end", header: t("col_end"), render: (o) => formatDateTime(o.end_ts) },
    { key: "energy", header: t("col_energy"), render: (o) => (o.energy_mwh ? groupDecimal(o.energy_mwh) : "-"), align: "right" },
    { key: "notice", header: t("col_notice"), render: (o) => doc(o.notice_doc_version_id) },
    { key: "approval", header: t("col_approval"), render: (o) => doc(o.approval_doc_version_id) },
  ];
  return (
    <section className={styles.panel} aria-label={t("outages_title")}>
      <h2>{t("outages_title")}</h2>
      <Table columns={columns} rows={outages} rowKey={(o) => o.id} emptyText={t("outages_empty")} />
    </section>
  );
}
