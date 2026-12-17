"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { LABELS_KO, type components } from "@covlens/contracts";
import { Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { errorText } from "../../../../../lib/errors";
import { metricName, nameOr, unitName } from "../../../../../lib/format";
import { ProjectFrame } from "../ProjectHeader";
import { ReferenceMarket } from "./ReferenceMarket";
import { OutagesPanel, SeriesPanel, TABLE_ROW_LIMIT } from "./Series";
import styles from "../assetTabs.module.css";

type ActualSnapshot = components["schemas"]["ActualSnapshot"];

const t = (key: string) => labelFor("projects", key);

// "MWh, date" from the server reads unit by unit; a single day ("2019-11-29/2019-11-29") is one date.
const unitsText = (units: string) => units.split(", ").filter((u) => u !== "").map(unitName).join(", ");
function periodLabelText(label: string): string {
  const [from, to] = label.split("/");
  return to === undefined ? label : from === to ? (from ?? label) : `${from} ~ ${to}`;
}

export function ActualsScreen({ pid }: { pid: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  // Metric and period live in the URL (frontend/CLAUDE.md); the server does the filtering.
  const metric = search.get("metric") ?? "";
  const from = search.get("from") ?? "";
  const to = search.get("to") ?? "";
  function setParam(key: "metric" | "from" | "to", value: string) {
    const next = new URLSearchParams(search.toString());
    if (value === "") next.delete(key);
    else next.set(key, value);
    const qs = next.toString();
    router.replace(qs === "" ? pathname : `${pathname}?${qs}`);
  }
  // The unfiltered answer also feeds the metric picker so choosing one does not empty the picker.
  const list = useQuery({ queryKey: ["actuals", pid, "", "", ""], queryFn: () => api.get("/v1/projects/{pid}/actuals", { params: { pid } }) });
  const filtered = metric !== "" || from !== "" || to !== "";
  const detail = useQuery({
    queryKey: ["actuals", pid, metric, from, to],
    enabled: filtered,
    queryFn: () => api.get("/v1/projects/{pid}/actuals", { params: { pid }, query: { metric: metric || undefined, from: from || undefined, to: to || undefined } }),
  });
  const view = filtered ? detail : list;
  // Too many points for a table: ask the server for the same window grouped by month (own cache key, D-58).
  const perMetric = new Map<string, number>();
  for (const p of view.data?.series ?? []) perMetric.set(p.metric, (perMetric.get(p.metric) ?? 0) + 1);
  const longest = Math.max(0, ...perMetric.values());
  const monthly = useQuery({
    queryKey: ["actuals", pid, "month", metric, from, to],
    enabled: longest > TABLE_ROW_LIMIT,
    queryFn: () => api.get("/v1/projects/{pid}/actuals", { params: { pid }, query: { metric: metric || undefined, from: from || undefined, to: to || undefined, bucket: "month" } }),
  });
  const metrics = [...new Set((list.data?.series ?? []).map((p) => p.metric))];
  const columns: readonly Column<ActualSnapshot>[] = [
    { key: "title", header: t("col_source"), render: (a) => <span className={styles.strong}>{a.title}</span> },
    { key: "period", header: t("col_target_period"), render: (a) => periodLabelText(a.period_label) },
    { key: "nature", header: t("col_nature"), render: (a) => labelFor("actual_nature", a.nature) },
    { key: "version", header: t("col_version"), render: (a) => a.version },
    { key: "unit", header: t("col_unit"), render: (a) => unitsText(a.unit) },
    { key: "validation", header: t("col_validation"), render: (a) => nameOr(LABELS_KO.ingest_status, a.validation) },
    {
      key: "source",
      header: "",
      render: (a) =>
        a.document_id ? (
          <Link className={`${styles.btn} ${styles.btnSmall}`} href={`/projects/${pid}/documents/${a.document_id}`}>
            {t("to_source")} <span aria-hidden="true">→</span>
          </Link>
        ) : null,
    },
  ];
  return (
    <ProjectFrame pid={pid} active="actuals">
      <section className={styles.panel} aria-labelledby="act-title">
        <div className={styles.panelHead}>
          <h2 id="act-title">{t("actuals_title")}</h2>
          <Link className={styles.btn} href={`/projects/${pid}/documents`}>
            ＋ {t("add_actual")}
          </Link>
        </div>
        {list.isPending ? <p role="status">{t("loading")}</p> : null}
        {list.isError ? <p role="alert">{errorText(list.error, t("load_error"))}</p> : null}
        {list.data ? <Table columns={columns} rows={list.data.items} rowKey={(a) => a.id} emptyText={t("no_actuals")} /> : null}
      </section>
      <ReferenceMarket pid={pid} />
      <section className={styles.panel} aria-label={t("actuals_filter")}>
        <h2>{t("actuals_filter")}</h2>
        <div className={styles.row}>
          <label>
            {t("f_metric")}
            <select value={metric} onChange={(e) => setParam("metric", e.target.value)}>
              <option value="">{t("f_all_metrics")}</option>
              {metrics.map((m) => (
                <option key={m} value={m}>
                  {metricName(m)}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("f_from")}
            <input type="date" value={from} max={to || undefined} onChange={(e) => setParam("from", e.target.value)} />
          </label>
          <label>
            {t("f_to")}
            <input type="date" value={to} min={from || undefined} onChange={(e) => setParam("to", e.target.value)} />
          </label>
        </div>
      </section>
      {view.isError ? <p role="alert">{errorText(view.error, t("load_error"))}</p> : null}
      {view.data ? (
        <>
          <SeriesPanel
            series={view.data.series ?? []}
            buckets={monthly.data?.buckets ?? []}
            monthly={{ loading: monthly.isLoading, error: monthly.isError ? errorText(monthly.error, t("load_error")) : null }}
          />
          <OutagesPanel outages={view.data.outages ?? []} />
        </>
      ) : null}
    </ProjectFrame>
  );
}
