"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import type { components } from "@covlens/contracts";
import { Icon, Table, type Column, type IconName } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { fill, formatDateTime, joinMeta, periodText } from "../../../lib/format";
import { rowTitle } from "../../../lib/rowTitle";
import { Badge } from "../../../components/ui";
import { AssetCell, VerdictSummary } from "../projects/AssetCell";
import { AssetThumb } from "../projects/AssetThumb";
import styles from "./dashboard.module.css";

type ProjectSummary = components["schemas"]["ProjectSummary"];
type TodoItem = components["schemas"]["TodoItem"];
type RecentRun = components["schemas"]["RecentRun"];
type AttentionFinding = components["schemas"]["AttentionFinding"];
type DashboardKpis = components["schemas"]["DashboardKpis"];

const t = (key: string) => labelFor("dashboard", key);
const dash = (v: string | number | null | undefined) => (v === null || v === undefined ? t("none") : String(v));

function todoHref(item: TodoItem): string {
  const base = `/projects/${item.project.id}`;
  switch (item.task) {
    case "follow_up":
      return "/reviews";
    case "failed_documents":
    case "rule_extraction":
      return `${base}/documents`;
    case "mapping_approval":
      return `${base}/rules?tab=mappings`;
    case "rule_approval":
      return `${base}/rules`;
  }
}

function TodoRow({ item, n }: { item: TodoItem; n: number }) {
  const title = item.task === "follow_up" ? (item.title ? rowTitle(item.title, item.title) : labelFor("todo_task", item.task)) : fill(labelFor("todo_task", item.task), { count: item.count });
  const meta =
    item.task === "follow_up"
      ? [fill(t("todo_followup_meta"), { report: dash(item.report), owner: dash(item.owner), due: dash(item.due) }), item.overdue ? t("overdue") : null].filter(Boolean).join(" · ")
      : t(`todo_${item.task}`);
  return (
    <li className={styles.todo} data-todo={item.task}>
      <span className={styles.pno}>{n}</span>
      <span className={item.kind === "decision" ? styles.tagReq : styles.tagReady}>{labelFor("todo_kind", item.kind)}</span>
      <span className={styles.pmain}>
        <b>{title}</b>
        <small>
          {item.project.name} · {meta}
        </small>
      </span>
      <Link className={styles.btn} href={todoHref(item)}>
        {t("todo_open")} <span aria-hidden="true">→</span>
      </Link>
    </li>
  );
}

// Same shape as a to-do row: "period · item: flag" over "asset · reason". The verdict badge replaces a priority
// label because the server ranks by verdict only (D-59).
function AttentionRow({ item, n }: { item: AttentionFinding; n: number }) {
  const f = item.finding;
  const flags = [...new Set(f.flags)].map((flag) => labelFor("flag", flag)).join(" · ");
  const name = rowTitle(f.item_key, f.title);
  const title = `${periodText({ period_label: item.period_label }) ?? "-"} · ${name}${flags === "" ? "" : `: ${flags}`}`;
  const reasons = f.reason_codes.map((c) => labelFor("reason_code", c)).join(" · ");
  return (
    <li className={styles.todo} data-attention={f.verdict}>
      <span className={styles.pno}>{n}</span>
      <Badge verdict={f.verdict} />
      <span className={styles.pmain}>
        <b>{title}</b>
        <small>{joinMeta([item.project.name, reasons || (f.rule_titles ?? []).join(" · ")])}</small>
      </span>
      <Link className={styles.btn} href={`/runs/${f.run_id}/findings/${f.id}`}>
        {t("attention_open")} <span aria-hidden="true">→</span>
      </Link>
    </li>
  );
}

type Kpi = { key: string; icon: IconName; tone: string | undefined; label: string; value: string; zero: boolean };

function kpis(k: DashboardKpis): Kpi[] {
  return [
    { key: "assets", icon: "layers", tone: styles.kDate, label: t("kpi_assets"), value: String(k.assets), zero: false },
    { key: "checks", icon: "checkSquare", tone: styles.kDate, label: t("kpi_checks"), value: `${k.checks_done} / ${k.checks_total}`, zero: false },
    { key: "breach", icon: "alert", tone: styles.kBad, label: t("kpi_breach"), value: String(k.suspected_breach), zero: k.suspected_breach === 0 },
    { key: "caution", icon: "alert", tone: k.caution > 0 ? styles.kWarn : undefined, label: t("kpi_caution"), value: String(k.caution), zero: k.caution === 0 },
    { key: "review", icon: "checkSquare", tone: undefined, label: t("kpi_review"), value: String(k.review_pending), zero: false },
  ];
}

const RISK_COLUMNS: readonly Column<ProjectSummary>[] = [
  { key: "asset", header: t("col_asset"), render: (p) => <AssetCell project={p} /> },
  { key: "strategy", header: t("col_strategy"), render: (p) => (p.profile ? labelFor("strategy", p.profile.strategy) : t("none")) },
  { key: "country", header: t("col_country"), render: (p) => (p.profile ? labelFor("country", p.profile.country) : t("none")) },
  { key: "readiness", header: t("col_readiness"), render: (p) => (p.readiness ? <span className={p.readiness === "ready" ? styles.tagOk : styles.tagWarn}>{labelFor("readiness", p.readiness)}</span> : t("none")) },
  { key: "actual", header: t("col_latest_actual"), render: (p) => dash(p.latest_actual_date) },
  { key: "check", header: t("col_latest_check"), render: (p) => dash(p.latest_run ? periodText(p.latest_run) : null) },
  { key: "verdict", header: t("col_verdict"), render: (p) => <VerdictSummary counts={p.latest_run?.counts} /> },
  { key: "next", header: t("col_next_test"), render: (p) => dash(p.next_test_date) },
  { key: "review", header: t("col_review"), render: (p) => (p.review_pending === null || p.review_pending === undefined ? t("none") : fill(t("review_count"), { count: p.review_pending })) },
];

type AssetType = components["schemas"]["AssetType"];

const recentColumns = (typeOf: (pid: string) => AssetType | undefined): readonly Column<RecentRun>[] => [
  {
    key: "run",
    header: t("col_run"),
    render: (r) => (
      <Link className={styles.strongLink} href={`/runs/${r.run.id}/progress`}>
        {r.run.run_no}
      </Link>
    ),
  },
  {
    key: "asset",
    header: t("col_asset"),
    render: (r) => (
      <span className={styles.assetInline}>
        <AssetThumb type={typeOf(r.run.project.id)} /> {r.run.project.name}
      </span>
    ),
  },
  { key: "type", header: t("col_type"), render: (r) => (r.reason ? labelFor("check_reason", r.reason) : t("none")) },
  { key: "period", header: t("col_period"), render: (r) => periodText({ period_label: r.period_label }) },
  { key: "status", header: t("col_status"), render: (r) => <span className={styles.tag}>{labelFor("run_status", r.run.status)}</span> },
  { key: "report", header: t("col_report"), render: (r) => (r.report_version === null || r.report_version === undefined ? t("none") : `v${r.report_version}`) },
  { key: "at", header: t("col_run_at"), render: (r) => formatDateTime(r.run.created_at) },
];

export function Dashboard() {
  const router = useRouter();
  const search = useSearchParams();
  const period = search.get("period");
  const query = useQuery({
    queryKey: ["dashboard", period],
    queryFn: () => api.get("/v1/dashboard", { query: period === null ? {} : { period } }),
  });
  const d = query.data;
  const done = d ? (d.status_counts.published ?? 0) : 0;
  const total = d ? d.kpis.checks_total : 0;
  const attention = d?.attention_findings ?? [];
  return (
    <div className={styles.page}>
      <div className={styles.hero}>
        <div>
          <h1>{t("title")}</h1>
          <p className={styles.muted}>{fill(t("subtitle"), { count: d?.kpis.assets ?? 0 })}</p>
        </div>
        <Link className={styles.btn} href="/projects?new=1">
          <Icon name="plus" size={16} /> {t("add_asset")}
        </Link>
      </div>
      {query.isPending ? <p role="status">{t("loading")}</p> : null}
      {query.isError ? <p role="alert">{t("load_error")}</p> : null}
      {d ? (
        <>
          <div className={styles.filter}>
            <label>
              {t("period")}
              <select value={d.period ?? ""} onChange={(e) => router.replace(e.target.value === "" ? "/" : `/?period=${encodeURIComponent(e.target.value)}`)}>
                <option value="">{t("period_all")}</option>
                {d.periods.map((p) => (
                  <option key={p.key} value={p.key}>
                    {periodText({ period_label: p.label })}
                  </option>
                ))}
              </select>
            </label>
            <small>{fill(t("refreshed"), { time: formatDateTime(d.refreshed_at) })}</small>
          </div>
          <div className={styles.kpi}>
            {kpis(d.kpis).map((k) => (
              <div key={k.key} className={`${styles.kt} ${k.tone} ${k.zero ? styles.zero : ""}`} data-kpi={k.key}>
                <span className={styles.kicon}>
                  <Icon name={k.icon} size={26} />
                </span>
                <div>
                  <b>{k.label}</b>
                  <div className={styles.metric}>{k.value}</div>
                </div>
              </div>
            ))}
          </div>
          <section className={styles.panel} aria-labelledby="dash-status">
            <div className={styles.panelHead}>
              <h2 id="dash-status">
                {t("status_title")} <small>{fill(t("status_done"), { done, total })}</small>
              </h2>
              <Link className={styles.btn} href="/runs">
                {t("go_runs")} <span aria-hidden="true">→</span>
              </Link>
            </div>
            <div className={styles.bar} role="presentation">
              <span style={{ width: total === 0 ? 0 : `${(done / total) * 100}%` }} />
            </div>
            <p className={styles.statusLine}>
              {Object.entries(d.status_counts).map(([status, n]) => (
                <span key={status}>
                  {labelFor("run_status", status)} <b>{n}</b>
                </span>
              ))}
            </p>
          </section>
          <section className={styles.panel} aria-labelledby="dash-todos">
            <div className={styles.panelHead}>
              <h2 id="dash-todos">
                {t("todos_title")} <small>{fill(t("todos_count"), { count: d.todos.length + attention.length })}</small>
              </h2>
            </div>
            {d.todos.length + attention.length === 0 ? <p className={styles.muted}>{t("no_todos")}</p> : null}
            {attention.length > 0 ? (
              <>
                <h3 className={styles.group}>
                  {t("attention_title")} <small>{attention.length}</small>
                </h3>
                <ol className={styles.plist} data-group="attention">
                  {attention.map((item, i) => (
                    <AttentionRow key={item.finding.id} item={item} n={i + 1} />
                  ))}
                </ol>
              </>
            ) : null}
            {d.todos.length > 0 ? (
              <>
                {attention.length > 0 ? <h3 className={styles.group}>{t("tasks_title")}</h3> : null}
                <ol className={styles.plist} data-group="todos">
                  {d.todos.map((item, i) => (
                    <TodoRow key={`${item.task}-${item.project.id}-${i}`} item={item} n={i + 1} />
                  ))}
                </ol>
              </>
            ) : null}
          </section>
          <section className={styles.panel} aria-labelledby="dash-risky">
            <h2 id="dash-risky">
              {t("risky_title")} <small>{fill(t("risky_count"), { shown: d.risky_assets.length, total: d.kpis.assets })}</small>
            </h2>
            <Table columns={RISK_COLUMNS} rows={d.risky_assets} rowKey={(p) => p.id} emptyText={t("none")} />
            <div className={styles.more}>
              <Link className={styles.btn} href="/projects?new=1">
                {t("all_assets")} <span aria-hidden="true">→</span>
              </Link>
            </div>
          </section>
          <section className={styles.panel} aria-labelledby="dash-recent">
            <h2 id="dash-recent">{t("recent_title")}</h2>
            <Table columns={recentColumns((pid) => d.risky_assets.find((p) => p.id === pid)?.profile?.asset_type)} rows={d.recent_runs} rowKey={(r) => r.run.id} emptyText={t("none")} />
            <div className={styles.more}>
              <Link className={styles.btn} href="/history">
                {t("go_history")} <span aria-hidden="true">→</span>
              </Link>
              <Link className={styles.btn} href="/reports">
                {t("go_reports")} <span aria-hidden="true">→</span>
              </Link>
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}
