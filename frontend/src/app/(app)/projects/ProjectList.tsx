"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Badge, Icon, Table, type Column } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { fill } from "../../../lib/format";
import type { components } from "@covlens/contracts";
import styles from "./projects.module.css";

type ProjectSummary = components["schemas"]["ProjectSummary"];

const t = (key: string) => labelFor("projects", key);

const COLUMNS: readonly Column<ProjectSummary>[] = [
  {
    key: "name",
    header: t("col_name"),
    render: (p) => (
      <div className={styles.assetCell}>
        <span className={styles.assetDot}>
          <Icon name="layers" size={14} />
        </span>
        <div>
          <Link className={styles.link} href={`/projects/${p.id}`}>
            {p.name}
          </Link>
          <div className={styles.muted}>{p.code}</div>
        </div>
      </div>
    ),
  },
  { key: "language", header: t("col_language"), render: (p) => p.language },
  {
    key: "latest_run",
    header: t("col_latest_run"),
    render: (p) =>
      p.latest_run === null || p.latest_run === undefined ? (
        <span className={styles.muted}>{t("no_run")}</span>
      ) : (
        <span className={styles.row}>
          {p.latest_run.run_no} · {labelFor("run_status", p.latest_run.status)}
          {p.latest_run.is_mock ? <Badge flag="mock" /> : null}
        </span>
      ),
  },
];

export function ProjectList() {
  const query = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects") });
  return (
    <div className={styles.page}>
      <h1 className={styles.title}>{t("title")}</h1>
      <p className={styles.sub}>{query.data ? fill(t("count"), { count: query.data.total }) : t("subtitle")}</p>
      <div className={styles.panel}>
        {query.isPending ? <p role="status">{t("loading")}</p> : null}
        {query.isError ? <p role="alert" className={styles.error}>{query.error.message}</p> : null}
        {query.data ? (
          <Table columns={COLUMNS} rows={query.data.items} rowKey={(p) => p.id} emptyText={t("empty")} />
        ) : null}
      </div>
    </div>
  );
}
