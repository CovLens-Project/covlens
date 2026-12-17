"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Table } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { fill, periodText } from "../../../../../lib/format";
import { findingColumns, useFindingDetails } from "../../../runs/[rid]/findings/FindingsTable";
import { ProjectFrame, useProject } from "../ProjectHeader";
import styles from "../assetTabs.module.css";


const COUNT_ORDER = ["normal", "caution", "suspected_breach", "undeterminable"] as const;
const t = (key: string) => labelFor("projects", key);

export function ResultsScreen({ pid }: { pid: string }) {
  const project = useProject(pid);
  const run = project.data?.latest_run ?? null;
  const findings = useQuery({
    queryKey: ["findings", run?.id],
    enabled: run !== null,
    queryFn: () => api.get("/v1/runs/{rid}/findings", { params: { rid: run?.id ?? "" } }),
  });
  // The same columns and per-row detail as the run's verdict table, so both screens read alike.
  const checklist = useQuery({
    queryKey: ["checklist", run?.id],
    enabled: run !== null,
    queryFn: () => api.get("/v1/runs/{rid}/checklist", { params: { rid: run?.id ?? "" } }),
  });
  const items = findings.data?.items ?? [];
  const detailOf = useFindingDetails(items);
  const checkOf = new Map((checklist.data?.items ?? []).map((c) => [c.finding_id, c.status]));
  const columns = findingColumns({ rid: run?.id ?? "", detailOf, checkOf });
  return (
    <ProjectFrame pid={pid} active="results">
      {run ? (
        <div className={styles.resHead}>
          <p>
            {periodText(run) ?? ""} · <span className={styles.tag}>{labelFor("run_status", run.status)}</span>
          </p>
          <Link className={`${styles.btn} ${styles.btnPrimary}`} href={`/runs/${run.id}/findings`}>
            {t("open_findings")} <span aria-hidden="true">→</span>
          </Link>
        </div>
      ) : null}
      <section className={styles.panel} aria-labelledby="res-title">
        <div className={styles.panelHead}>
          <h2 id="res-title">
            {t("results_title")}
            {run ? <small>{fill(t("results_run"), { period: periodText(run) ?? "", run: run.run_no })}</small> : null}
          </h2>
        </div>
        {run?.counts ? (
          <div className={styles.resTiles} data-testid="result-tiles">
            {COUNT_ORDER.map((v) => (
              <div key={v} className={styles.resTile}>
                <b>{run.counts?.[v] ?? 0}</b>
                <span>{labelFor("verdict", v)}</span>
              </div>
            ))}
          </div>
        ) : null}
        {project.isPending ? <p role="status">{t("loading")}</p> : null}
        {project.data && run === null ? (
          <div className={styles.empty}>
            <b>{t("no_results")}</b>
            <p>{t("no_results_hint")}</p>
          </div>
        ) : null}
        {findings.isError ? <p role="alert">{findings.error.message}</p> : null}
        {findings.data ? (
          findings.data.items.length === 0 ? (
            <div className={styles.empty}>
              <b>{t("no_results")}</b>
            </div>
          ) : (
            <Table columns={columns} rows={findings.data.items} rowKey={(f) => f.id} emptyText={t("no_results")} />
          )
        ) : null}
      </section>
    </ProjectFrame>
  );
}
