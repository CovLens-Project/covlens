"use client";

import { useQuery } from "@tanstack/react-query";
import { LABELS_KO, type components } from "@covlens/contracts";
import { Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { groupDecimal, nameOr } from "../../../../../lib/format";
import { useProject } from "../ProjectHeader";
import styles from "../assetTabs.module.css";

type MarketSnapshotOut = components["schemas"]["MarketSnapshotOut"];
type Row = { key: string; series: string; snapshot: MarketSnapshotOut; stats: Record<string, unknown> | null };

const t = (key: string) => labelFor("projects", key);

// One row per stored MID series of the latest run. The numbers are the stored summary as it is; the response has
// no per-outage split, so the outage column of the team screen has nothing to show (D-60).
function rowsOf(items: readonly MarketSnapshotOut[]): Row[] {
  return items
    .filter((s) => s.indicator === "MID")
    .flatMap((s) => {
      const series = s.summary.series;
      if (typeof series !== "object" || series === null) return [];
      return Object.entries(series as Record<string, Record<string, unknown> | null>).map(([name, stats]) => ({ key: `${s.id}-${name}`, series: name, snapshot: s, stats }));
    });
}

const COLUMNS: readonly Column<Row>[] = [
  { key: "series", header: t("market_col_series"), render: (r) => nameOr(LABELS_KO.market_series, r.series) },
  { key: "period", header: t("market_col_period"), render: (r) => `${r.snapshot.period_start.slice(0, 10)} ~ ${r.snapshot.period_end.slice(0, 10)}` },
  { key: "mean", header: t("market_col_mean"), render: (r) => groupDecimal(r.stats?.mean) },
  { key: "range", header: t("market_col_range"), render: (r) => `${groupDecimal(r.stats?.min)} ~ ${groupDecimal(r.stats?.max)}` },
  { key: "count", header: t("market_col_count"), render: (r) => groupDecimal(r.stats?.count ?? 0) },
];

export function ReferenceMarket({ pid }: { pid: string }) {
  const project = useProject(pid);
  const rid = project.data?.latest_run?.id ?? "";
  const q = useQuery({ queryKey: ["market", rid], enabled: rid !== "", queryFn: () => api.get("/v1/runs/{rid}/market-snapshots", { params: { rid } }) });
  const rows = rowsOf(q.data?.items ?? []);
  if (rows.length === 0) return null;
  return (
    <section className={styles.panel} aria-labelledby="act-market" data-testid="reference-market">
      <h2 id="act-market">{t("market_title")}</h2>
      <p className={styles.muted}>{t("market_note")}</p>
      <h3>{nameOr(LABELS_KO.market_indicator, "MID")}</h3>
      <Table columns={COLUMNS} rows={rows} rowKey={(r) => r.key} emptyText={t("none")} />
    </section>
  );
}
