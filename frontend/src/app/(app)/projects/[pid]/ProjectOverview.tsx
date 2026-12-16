"use client";

import Link from "next/link";
import { Badge } from "../../../../components/ui";
import { labelFor } from "../../../../components/ui/labels";
import { fill } from "../../../../lib/format";
import { ProjectFrame, useProject } from "./ProjectHeader";
import styles from "../projects.module.css";

const t = (key: string) => labelFor("projects", key);

export function ProjectOverview({ pid }: { pid: string }) {
  return (
    <ProjectFrame pid={pid} active="overview">
      <Overview pid={pid} />
    </ProjectFrame>
  );
}

function Overview({ pid }: { pid: string }) {
  const { data: p, isPending } = useProject(pid);
  if (isPending || !p) return <p role="status">{t("loading")}</p>;
  const run = p.latest_run;
  return (
    <section className={styles.panel}>
      <h2>{t("latest_run_title")}</h2>
      <dl className={styles.cards}>
        <div className={styles.card}>
          <dt>{t("code")}</dt>
          <dd>{p.code}</dd>
        </div>
        <div className={styles.card}>
          <dt>{t("tab_documents")}</dt>
          <dd>{fill(t("documents_count"), { count: p.document_count })}</dd>
        </div>
        <div className={styles.card}>
          <dt>{t("auto_publish")}</dt>
          <dd>{p.auto_publish ? t("auto_publish_on") : t("auto_publish_off")}</dd>
        </div>
        <div className={styles.card}>
          <dt>{t("col_latest_run")}</dt>
          <dd className={styles.row}>
            {run ? (
              <>
                {run.run_no} · {labelFor("run_status", run.status)}
                {run.is_mock ? <Badge flag="mock" /> : null}
                <span className={styles.muted}>
                  {t("period")} {run.period_start} ~ {run.period_end}
                </span>
              </>
            ) : (
              t("no_run")
            )}
          </dd>
        </div>
      </dl>
      <p>
        <Link className={styles.cta} href={`/runs/new?project_id=${pid}`}>
          {t("start_run")} <span aria-hidden="true">→</span>
        </Link>
      </p>
    </section>
  );
}
