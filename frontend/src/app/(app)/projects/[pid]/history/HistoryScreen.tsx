"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { components } from "@covlens/contracts";
import { Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { formatDateTime } from "../../../../../lib/format";
import { AssetThumb } from "../../AssetThumb";
import { ProjectFrame, useProject } from "../ProjectHeader";
import { useAssetRuns } from "../useAssetRuns";
import styles from "../assetTabs.module.css";

type RunSummary = components["schemas"]["RunSummary"];
type ReportListItem = components["schemas"]["ReportListItem"];
type AssetType = components["schemas"]["AssetType"];

const t = (key: string) => labelFor("projects", key);

export function HistoryScreen({ pid }: { pid: string }) {
  const project = useProject(pid);
  const runs = useAssetRuns(pid);
  const reports = useQuery({ queryKey: ["reports", { project_id: pid }], queryFn: () => api.get("/v1/reports", { query: { project_id: pid } }) });
  const type: AssetType | undefined = project.data?.profile?.asset_type;
  const name = project.data?.name ?? "";
  const periodByRun = new Map((runs.data?.items ?? []).map((r) => [r.id, r.period_label ?? `${r.period.start} ~ ${r.period.end}`]));
  const asset = (
    <span className={styles.row}>
      <AssetThumb type={type} /> {name}
    </span>
  );

  const runColumns: readonly Column<RunSummary>[] = [
    {
      key: "run",
      header: t("col_run"),
      render: (r) => (
        <Link className={styles.strong} href={`/runs/${r.id}/progress`}>
          {r.run_no}
        </Link>
      ),
    },
    { key: "asset", header: t("col_asset"), render: () => asset },
    { key: "period", header: t("col_target_period"), render: (r) => periodByRun.get(r.id) },
    { key: "status", header: t("col_status"), render: (r) => <span className={styles.tag}>{labelFor("run_status", r.status)}</span> },
    { key: "at", header: t("col_run_at"), render: (r) => formatDateTime(r.created_at) },
  ];
  const reportColumns: readonly Column<ReportListItem>[] = [
    { key: "asset", header: t("col_asset"), render: () => asset },
    { key: "period", header: t("col_target_period"), render: (r) => periodByRun.get(r.run_id) ?? t("none") },
    { key: "run", header: t("col_report_run"), render: (r) => `${r.run_no} · ${r.version === null || r.version === undefined ? t("none") : `v${r.version}`}` },
    { key: "status", header: t("col_status"), render: (r) => <span className={styles.tag}>{r.published ? t("report_published") : t("report_draft")}</span> },
    { key: "at", header: t("col_published_at"), render: (r) => (r.published_at ? formatDateTime(r.published_at) : t("none")) },
    {
      key: "view",
      header: "",
      render: (r) => (
        <Link className={`${styles.btn} ${styles.btnSmall}`} href={`/runs/${r.run_id}/review`}>
          {t("view")}
        </Link>
      ),
    },
  ];
  return (
    <ProjectFrame pid={pid} active="history">
      <section className={styles.panel} aria-labelledby="hist-runs">
        <h2 id="hist-runs">{t("runs_title")}</h2>
        {runs.isPending ? <p role="status">{t("loading")}</p> : null}
        {runs.isError ? <p role="alert">{runs.error.message}</p> : null}
        {runs.data ? (
          runs.data.items.length === 0 ? (
            <div className={styles.empty}>
              <b>{t("no_checks")}</b>
            </div>
          ) : (
            <Table columns={runColumns} rows={runs.data.items} rowKey={(r) => r.id} emptyText={t("no_checks")} />
          )
        ) : null}
      </section>
      <section className={styles.panel} aria-labelledby="hist-reports">
        <h2 id="hist-reports">{t("reports_title")}</h2>
        {reports.isError ? <p role="alert">{reports.error.message}</p> : null}
        {reports.data ? (
          reports.data.items.length === 0 ? (
            <div className={styles.empty}>
              <b>{t("no_reports")}</b>
            </div>
          ) : (
            <Table columns={reportColumns} rows={reports.data.items} rowKey={(r) => r.run_id} emptyText={t("no_reports")} />
          )
        ) : null}
      </section>
    </ProjectFrame>
  );
}
