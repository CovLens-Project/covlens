"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { components } from "@covlens/contracts";
import { Badge, FlagBadges, Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { fill } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import { ProjectFrame, useProject } from "../ProjectHeader";
import styles from "../assetTabs.module.css";

type FindingRow = components["schemas"]["FindingRow"];

const COUNT_ORDER = ["normal", "caution", "suspected_breach", "undeterminable"] as const;
const t = (key: string) => labelFor("projects", key);

const COLUMNS: readonly Column<FindingRow>[] = [
  { key: "item", header: labelFor("findings", "col_item"), render: (f) => <span className={styles.strong}>{rowTitle(f.item_key, f.title)}</span> },
  { key: "verdict", header: t("col_verdict"), render: (f) => (
      <>
        <Badge verdict={f.verdict} inTable /> <FlagBadges flags={[...new Set(f.flags)]} />
      </>
    ),
  },
];

export function ResultsScreen({ pid }: { pid: string }) {
  const project = useProject(pid);
  const run = project.data?.latest_run ?? null;
  const findings = useQuery({
    queryKey: ["findings", run?.id],
    enabled: run !== null,
    queryFn: () => api.get("/v1/runs/{rid}/findings", { params: { rid: run?.id ?? "" } }),
  });
  return (
    <ProjectFrame pid={pid} active="results">
      {run ? (
        <div className={styles.resHead}>
          <p>
            {run.period_label ?? `${run.period_start} ~ ${run.period_end}`} · <span className={styles.tag}>{labelFor("run_status", run.status)}</span>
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
            {run ? <small>{fill(t("results_run"), { period: run.period_label ?? `${run.period_start} ~ ${run.period_end}`, run: run.run_no })}</small> : null}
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
            <Table columns={COLUMNS} rows={findings.data.items} rowKey={(f) => f.id} emptyText={t("no_results")} />
          )
        ) : null}
      </section>
    </ProjectFrame>
  );
}
