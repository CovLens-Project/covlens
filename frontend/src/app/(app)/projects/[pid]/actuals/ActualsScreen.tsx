"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { components } from "@covlens/contracts";
import { Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { ProjectFrame } from "../ProjectHeader";
import styles from "../assetTabs.module.css";

type ActualSnapshot = components["schemas"]["ActualSnapshot"];

const t = (key: string) => labelFor("projects", key);

export function ActualsScreen({ pid }: { pid: string }) {
  const list = useQuery({ queryKey: ["actuals", pid], queryFn: () => api.get("/v1/projects/{pid}/actuals", { params: { pid } }) });
  const columns: readonly Column<ActualSnapshot>[] = [
    { key: "title", header: t("col_source"), render: (a) => <span className={styles.strong}>{a.title}</span> },
    { key: "period", header: t("col_target_period"), render: (a) => a.period_label },
    { key: "nature", header: t("col_nature"), render: (a) => labelFor("actual_nature", a.nature) },
    { key: "version", header: t("col_version"), render: (a) => a.version },
    { key: "unit", header: t("col_unit"), render: (a) => a.unit },
    { key: "validation", header: t("col_validation"), render: (a) => a.validation },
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
        {list.isError ? <p role="alert">{list.error.message}</p> : null}
        {list.data ? <Table columns={columns} rows={list.data.items} rowKey={(a) => a.id} emptyText={t("no_actuals")} /> : null}
      </section>
    </ProjectFrame>
  );
}
