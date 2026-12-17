"use client";

import { useQueries, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { components } from "@covlens/contracts";
import { Table, type Column } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { fill, periodText } from "../../../lib/format";
import { AssetThumb } from "../projects/AssetThumb";
import { t } from "./format";
import styles from "./inbox.module.css";

type RunSummary = components["schemas"]["RunSummary"];
type ReviewRequestOut = components["schemas"]["ReviewRequestOut"];
type Row = { run: RunSummary; request: ReviewRequestOut };

// Team screen's "발행 전 결정": the open review requests of runs waiting for a person, each opening its run's decision screen.
export function PreDecisions() {
  const runs = useQuery({ queryKey: ["runs", {}], queryFn: () => api.get("/v1/runs") });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects", { query: { limit: 500 } }) });
  const waiting = (runs.data?.items ?? []).filter((r) => r.status === "waiting_review");
  const reviews = useQueries({
    queries: waiting.map((r) => ({ queryKey: ["review", r.id], queryFn: () => api.get("/v1/runs/{rid}/review", { params: { rid: r.id } }) })),
  });
  const rows: Row[] = waiting.flatMap((run, i) => (reviews[i]?.data?.requests ?? []).filter((q) => q.status === "pending").map((request) => ({ run, request })));
  const failed = reviews.find((q) => q.isError);
  if (failed?.isError) return <p role="alert">{failed.error.message}</p>;
  if (rows.length === 0) return null;
  const typeOf = (pid: string) => projects.data?.items.find((p) => p.id === pid)?.profile?.asset_type;
  const columns: readonly Column<Row>[] = [
    {
      key: "asset",
      header: t("col_asset"),
      render: ({ run }) => (
        <span className={styles.asset}>
          <AssetThumb type={typeOf(run.project.id)} /> {run.project.name}
        </span>
      ),
    },
    { key: "period", header: t("pre_col_period"), render: ({ run }) => periodText({ period_label: run.period_label, period_start: run.period.start, period_end: run.period.end }) ?? "" },
    { key: "kind", header: t("pre_col_kind"), render: ({ request }) => labelFor("review_request_kind", request.kind) },
    { key: "item", header: t("pre_col_item"), render: ({ request }) => <b>{request.title}</b> },
    {
      key: "open",
      header: "",
      render: ({ run }) => (
        <Link className={styles.btnPrimary} href={`/runs/${run.id}/review`}>
          {t("pre_open")} <span aria-hidden="true">→</span>
        </Link>
      ),
    },
  ];
  return (
    <section className={styles.panel} aria-labelledby="inbox-pre">
      <h2 id="inbox-pre">
        {t("pre_title")} <small>{fill(t("pre_count"), { count: rows.length })}</small>
      </h2>
      <p className={styles.preHelp}>{t("pre_help")}</p>
      <Table columns={columns} rows={rows} rowKey={({ run, request }) => `${run.id}:${request.id}`} emptyText="" />
    </section>
  );
}
