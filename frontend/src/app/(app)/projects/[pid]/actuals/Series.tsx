"use client";

import type { components } from "@covlens/contracts";
import { Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { fill, formatDateTime } from "../../../../../lib/format";
import styles from "../assetTabs.module.css";

type ActualPoint = components["schemas"]["ActualPoint"];
type OutageOut = components["schemas"]["OutageOut"];

const t = (key: string) => labelFor("projects", key);

// More than this many rows is not readable as a table; the chart still draws every point (D-48 leftover, no client-side bucketing).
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
    <svg role="img" aria-label={fill(t("chart_label"), { metric })} viewBox={`0 0 ${W} ${H}`} width="100%" height={H} preserveAspectRatio="none" data-testid="series-chart">
      <polyline points={path} fill="none" stroke="currentColor" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function PointsTable({ points }: { points: readonly ActualPoint[] }) {
  const shown = points.slice(-TABLE_ROW_LIMIT);
  const columns: readonly Column<ActualPoint>[] = [
    { key: "ts", header: t("col_ts"), render: (p) => formatDateTime(p.ts) },
    { key: "value", header: t("col_value"), render: (p) => (p.value ? `${p.value}${p.unit ? ` ${p.unit}` : ""}` : "-"), align: "right" },
  ];
  return (
    <>
      <Table columns={columns} rows={shown} rowKey={(p) => `${p.metric}-${p.ts}`} emptyText={t("series_empty")} />
      {points.length > shown.length ? <p className={styles.small}>{fill(t("series_shown"), { shown: shown.length })}</p> : null}
    </>
  );
}

export function SeriesPanel({ series }: { series: readonly ActualPoint[] }) {
  const byMetric = new Map<string, ActualPoint[]>();
  for (const p of series) byMetric.set(p.metric, [...(byMetric.get(p.metric) ?? []), p]);
  return (
    <section className={styles.panel} aria-label={t("series_title")}>
      <h2>{t("series_title")}</h2>
      {byMetric.size === 0 ? <p className={styles.muted}>{t("series_empty")}</p> : null}
      {[...byMetric].map(([metric, points]) => (
        <div key={metric} data-metric={metric}>
          <h3>
            {metric} <small>{fill(t("series_count"), { count: points.length })}</small>
          </h3>
          <Line metric={metric} points={points} />
          <PointsTable points={points} />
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
    { key: "energy", header: t("col_energy"), render: (o) => o.energy_mwh ?? "-", align: "right" },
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
