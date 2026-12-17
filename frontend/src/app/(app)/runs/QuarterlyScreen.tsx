"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import type { components } from "@covlens/contracts";
import { Icon, Table, type Column } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { formatDateTime, periodText } from "../../../lib/format";
import { RetryRun } from "./RetryRun";
import styles from "./quarterly.module.css";

type RunSummary = components["schemas"]["RunSummary"];
type DueCheck = components["schemas"]["DueCheck"];
type AssetType = components["schemas"]["AssetType"];

const t = (key: string) => labelFor("quarterly", key);
const NOT_RECEIVED = "not_received";

const periodOf = (r: RunSummary) => periodText({ period_label: r.period_label, period_start: r.period.start, period_end: r.period.end }) ?? "";
const yearOf = (d: string | null | undefined) => (d ? d.slice(0, 4) : "");

type Filters = { asset: string; period: string; status: string; year: string; latest: boolean };

function Select({ label, value, options, onChange }: { label: string; value: string; options: readonly { value: string; label: string }[]; onChange: (v: string) => void }) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("all")}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function Empty({ text }: { text: string }) {
  return (
    <div className={styles.empty}>
      <h3>{text}</h3>
      <p>{t("empty_hint")}</p>
    </div>
  );
}

const uniq = (xs: readonly string[]) => [...new Set(xs.filter(Boolean))];

// Wireframe v3 "분기별 점검": due periods to receive, then received checks, both under one filter bar.
export function QuarterlyScreen() {
  const runs = useQuery({ queryKey: ["runs", {}], queryFn: () => api.get("/v1/runs") });
  const due = useQuery({ queryKey: ["checks-due"], queryFn: () => api.get("/v1/checks/due") });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects", { query: { limit: 500 } }) });
  const [f, setF] = useState<Filters>({ asset: "", period: "", status: "", year: "", latest: false });
  const set = (k: keyof Filters) => (v: string) => setF((x) => ({ ...x, [k]: k === "latest" ? v === "1" : v }));

  const typeOf = (pid: string): AssetType | undefined => projects.data?.items.find((p) => p.id === pid)?.profile?.asset_type;
  const asset = (ref: { id: string; name: string }) => (
    <span className={styles.asset}>
      <span className={styles.thumb} aria-hidden="true">
        <Icon name={typeOf(ref.id) === "solar" ? "sun" : typeOf(ref.id) === undefined ? "layers" : "approx"} size={16} />
      </span>
      {ref.name}
    </span>
  );

  const runItems = runs.data?.items ?? [];
  const dueItems = due.data?.items ?? [];
  const assets = new Map([...dueItems.map((d) => [d.project.id, d.project.name] as const), ...runItems.map((r) => [r.project.id, r.project.name] as const)]);
  const periods = uniq([...dueItems.map((d) => d.period_label), ...runItems.map(periodOf)]);
  const statuses = uniq([NOT_RECEIVED, ...runItems.map((r) => r.status)]);
  const years = uniq(dueItems.map((d) => yearOf(d.test_date))).sort();

  const dueRows = dueItems.filter(
    (d) => (!f.asset || d.project.id === f.asset) && (!f.period || d.period_label === f.period) && (!f.status || f.status === NOT_RECEIVED) && (!f.year || yearOf(d.test_date) === f.year),
  );
  // Runs arrive newest first, so the first run of an asset is its latest.
  const latestIds = new Set([...new Map(runItems.map((r) => [r.project.id, r.id] as const).reverse()).values()]);
  const runRows = runItems.filter(
    (r) => (!f.asset || r.project.id === f.asset) && (!f.period || periodOf(r) === f.period) && (!f.status || r.status === f.status) && !f.year && (!f.latest || latestIds.has(r.id)),
  );

  const dueColumns: readonly Column<DueCheck>[] = [
    { key: "asset", header: t("col_asset"), render: (d) => asset(d.project) },
    { key: "period", header: t("col_period"), render: (d) => d.period_label },
    { key: "test", header: t("col_test_date"), render: (d) => d.test_date ?? t("none") },
    { key: "status", header: t("col_status"), render: () => <span className={styles.state}>{t("not_received")}</span> },
    { key: "run", header: t("col_latest_run"), render: () => t("none") },
    {
      key: "go",
      header: "",
      align: "right",
      render: (d) => (
        <Link className={styles.rowAction} href={`/runs/new?project_id=${d.project.id}&start=${d.period.start}&end=${d.period.end}`}>
          {t("receive")} <span aria-hidden="true">→</span>
        </Link>
      ),
    },
  ];
  const runColumns: readonly Column<RunSummary>[] = [
    { key: "asset", header: t("col_asset"), render: (r) => asset(r.project) },
    { key: "period", header: t("col_period"), render: (r) => periodOf(r) },
    { key: "test", header: t("col_test_date"), render: () => t("none") },
    {
      key: "status",
      header: t("col_status"),
      render: (r) => (
        <span>
          <span className={styles.state}>{labelFor("run_status", r.status)}</span>
          {r.status === "failed" ? <RetryRun rid={r.id} /> : null}
        </span>
      ),
    },
    {
      key: "run",
      header: t("col_latest_run"),
      render: (r) => (
        <span>
          <b>{r.run_no}</b> <small className={styles.muted}>{formatDateTime(r.created_at)}</small>
        </span>
      ),
    },
    {
      key: "open",
      header: "",
      align: "right",
      render: (r) => (
        <Link className={styles.rowAction} href={`/runs/${r.id}/progress`}>
          {t("open")} <span aria-hidden="true">→</span>
        </Link>
      ),
    },
  ];

  return (
    <div className={styles.page}>
      <div className={styles.head}>
        <div>
          <h1>{t("title")}</h1>
          <p className={styles.sub}>{t("subtitle")}</p>
        </div>
        <Link className={styles.primary} href="/runs/new">
          ＋ {t("new")}
        </Link>
      </div>
      <section className={`${styles.panel} ${styles.filter}`}>
        <Select label={t("f_asset")} value={f.asset} options={[...assets].map(([value, label]) => ({ value, label }))} onChange={set("asset")} />
        <Select label={t("f_period")} value={f.period} options={periods.map((p) => ({ value: p, label: p }))} onChange={set("period")} />
        <Select label={t("f_status")} value={f.status} options={statuses.map((s) => ({ value: s, label: s === NOT_RECEIVED ? t("not_received") : labelFor("run_status", s) }))} onChange={set("status")} />
        <Select label={t("f_test_year")} value={f.year} options={years.map((y) => ({ value: y, label: y }))} onChange={set("year")} />
        <Select label={t("f_latest")} value={f.latest ? "1" : ""} options={[{ value: "1", label: t("latest_only") }]} onChange={set("latest")} />
      </section>
      <section className={styles.panel} aria-labelledby="q-due">
        <h2 id="q-due">
          {t("due_title")} <small>{dueRows.length}</small>
        </h2>
        {due.isPending ? <p role="status">{t("loading")}</p> : null}
        {due.isError ? <p role="alert">{due.error.message}</p> : null}
        {due.data && dueRows.length > 0 ? <Table columns={dueColumns} rows={dueRows} rowKey={(d) => `${d.project.id}-${d.period.start}-${d.period.end}`} emptyText={t("due_empty")} /> : null}
        {due.data && dueRows.length === 0 ? <Empty text={t("due_empty")} /> : null}
      </section>
      <section className={styles.panel} aria-labelledby="q-received">
        <h2 id="q-received">
          {t("received_title")} <small>{runRows.length}</small>
        </h2>
        {runs.isPending ? <p role="status">{t("loading")}</p> : null}
        {runs.isError ? <p role="alert">{runs.error.message}</p> : null}
        {runs.data && runRows.length > 0 ? <Table columns={runColumns} rows={runRows} rowKey={(r) => r.id} emptyText={t("received_empty")} /> : null}
        {runs.data && runRows.length === 0 ? <Empty text={t("received_empty")} /> : null}
      </section>
    </div>
  );
}
