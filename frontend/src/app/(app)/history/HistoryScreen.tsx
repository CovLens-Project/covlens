"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import type { components } from "@covlens/contracts";
import { Dialog, Icon, Pager, Table, type Column, type IconName } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { eventLabel, isSystemActor } from "../../../lib/audit";
import { fill, formatDateTime, periodText } from "../../../lib/format";
import { AssetThumb } from "../projects/AssetThumb";
import { EmptyBox } from "../reports/EmptyBox";
import { ChipRow, FilterBar, type Chip } from "../reports/FilterBar";
import reportStyles from "../reports/reports.module.css";
import styles from "./history.module.css";

type RunSummary = components["schemas"]["RunSummary"];
type RunStatus = components["schemas"]["RunStatus"];
type HistoryItem = components["schemas"]["HistoryItem"];
type HistoryKind = components["schemas"]["HistoryKind"];
type ReportListItem = components["schemas"]["ReportListItem"];
type AssetType = components["schemas"]["AssetType"];

const t = (key: string) => labelFor("history", key);
const PAGE = 20;
const KINDS: readonly HistoryKind[] = ["decision", "rule", "run", "data"];
const KIND_ICON: Record<HistoryKind, IconName> = { decision: "report", rule: "file", run: "clock", data: "layers" };
const periodOf = (r: RunSummary) => periodText({ period_label: r.period_label, period_start: r.period.start, period_end: r.period.end }) ?? "";

// Wireframe v3 RSTEP: where a run stands, by its status.
export function stageOf(s: RunStatus): string {
  switch (s) {
    case "queued":
      return t("stage_queued");
    case "running":
      return t("stage_running");
    case "waiting_supplement":
    case "failed":
      return t("stage_stopped");
    case "waiting_review":
    case "waiting_publish":
      return t("stage_review");
    case "published":
      return t("stage_published");
    case "rejected":
    case "invalidated":
      return t("stage_rejected");
  }
}

// Feed dates read in Korea time, as every other timestamp on screen.
const PARTS = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", year: "numeric", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: true });
function partsOf(iso: string) {
  const p = Object.fromEntries(PARTS.formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  const month = Number(p.month);
  const q = Math.floor((month - 1) / 3);
  return { year: p.year ?? "", month, day: Number(p.day), time: `${p.dayPeriod ?? ""} ${p.hour ?? ""}:${p.minute ?? ""}`, quarter: fill(t("quarter"), { year: p.year ?? "", from: q * 3 + 1, to: q * 3 + 3 }) };
}

export function RunDetailPanel({ run, runs, report, assetName, type }: { run: RunSummary; runs: readonly RunSummary[]; report: ReportListItem | undefined; assetName: string; type: AssetType | undefined }) {
  const detail = useQuery({ queryKey: ["run", run.id], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid: run.id } }) });
  const c = run.counts;
  const later = runs.filter((r) => r.previous_run_no === run.run_no);
  const chain = [run.previous_run_no ? fill(t("prev"), { run: run.previous_run_no }) : null, ...later.map((r) => fill(t("next"), { run: r.run_no }))].filter(Boolean).join(" · ");
  const review = report?.published && report.version ? fill(t("review_published"), { version: report.version }) : run.status === "rejected" ? t("review_rejected") : run.status === "waiting_review" ? t("review_waiting") : t("none");
  const item = (label: string, value: React.ReactNode) => (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
  return (
    <section className={reportStyles.panel} aria-labelledby="hist-sel">
      <div className={styles.selHead}>
        <h2 id="hist-sel">{fill(t("sel_title"), { run: run.run_no })}</h2>
        <span className={reportStyles.tag}>{labelFor("run_status", run.status)}</span>
      </div>
      <dl className={styles.rdl}>
        {item(
          t("d_asset"),
          <span className={reportStyles.asset}>
            <AssetThumb type={type} /> {assetName}
          </span>,
        )}
        {item(t("d_period"), fill(t("period_ref"), { period: periodOf(run), date: run.reference_date }))}
        {item(t("d_reason"), run.reason ? labelFor("check_reason", run.reason) : t("none"))}
        {item(t("d_chain"), chain || t("none"))}
        {item(t("d_stage"), stageOf(run.status))}
        {item(t("d_verdicts"), fill(t("verdict_counts"), { breach: c.suspected_breach, caution: c.caution, undet: c.undeterminable, normal: c.normal }))}
        {item(t("d_review"), review)}
        {item(t("d_report"), report?.published && report.version ? fill(t("report_published"), { version: report.version }) : t("none"))}
      </dl>
      <h3 className={styles.asub}>{t("inputs")}</h3>
      {detail.isError ? <p className={reportStyles.muted}>{t("inputs_error")}</p> : null}
      {detail.data ? (
        <ul className={styles.inputs}>
          {detail.data.inputs.map((i) => (
            <li key={`${i.role}-${i.title}`}>
              {labelFor("document_role", i.role)} · {i.title} · {i.version_label}
            </li>
          ))}
          {run.rules_label ? <li>{run.rules_label}</li> : null}
        </ul>
      ) : null}
      <div className={styles.actions}>
        <Link className={reportStyles.btnSmall} href={`/runs/${run.id}/findings`}>
          {t("view_findings")}
        </Link>
        {report?.publication_id ? (
          <Link className={reportStyles.btnSmall} href={`/reports?sel=pub%3A${report.publication_id}`}>
            {t("view_report")}
          </Link>
        ) : null}
      </div>
    </section>
  );
}

function AuditFeed({ items, many, nameOf, typeOf }: { items: readonly HistoryItem[]; many: boolean; nameOf: (pid: string | null | undefined) => string; typeOf: (pid: string | null | undefined) => AssetType | undefined }) {
  const [kind, setKind] = useState<HistoryKind | "">("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<number | null>(null);
  const list = items.filter((x) => !kind || x.kind === kind);
  const count = (k: HistoryKind) => items.filter((x) => x.kind === k).length;
  const start = (Math.min(page, Math.max(1, Math.ceil(list.length / PAGE))) - 1) * PAGE;
  const shown = list.slice(start, start + PAGE);
  // Per-quarter counts cover the whole filtered list, groups only the page (wireframe v3 auditFeed).
  const perQuarter = new Map<string, Map<HistoryKind, number>>();
  for (const x of list) {
    const q = partsOf(x.at).quarter;
    const m = perQuarter.get(q) ?? new Map<HistoryKind, number>();
    m.set(x.kind, (m.get(x.kind) ?? 0) + 1);
    perQuarter.set(q, m);
  }
  const groups: { q: string; rows: { x: HistoryItem; i: number }[] }[] = [];
  shown.forEach((x, j) => {
    const q = partsOf(x.at).quarter;
    if (groups.at(-1)?.q !== q) groups.push({ q, rows: [] });
    groups.at(-1)?.rows.push({ x, i: start + j });
  });
  const human = (x: HistoryItem) => x.actor !== "agent" && !isSystemActor(x.actor);
  const actorText = (x: HistoryItem) => (isSystemActor(x.actor) ? t("system") : human(x) ? (x.actor_name ?? t("person")) : t("agent"));
  const cur = open === null ? undefined : list[open];

  if (items.length === 0) return <EmptyBox title={t("audit_empty")} hint={t("audit_empty_hint")} />;
  return (
    <>
      <div className={styles.kinds} role="group" aria-label={t("audit_title")}>
        <button type="button" aria-pressed={kind === ""} onClick={() => (setKind(""), setPage(1))}>
          {t("all")} <small>{items.length}</small>
        </button>
        {KINDS.map((k) => (
          <button key={k} type="button" aria-pressed={kind === k} onClick={() => (setKind(k), setPage(1))}>
            <i className={styles.kdot} data-kind={k} aria-hidden="true" />
            {labelFor("history_kind", k)} <small>{count(k)}</small>
          </button>
        ))}
      </div>
      {groups.map((g) => (
        <section key={g.q} className={styles.aq} aria-label={g.q}>
          <header>
            <b>{g.q}</b>
            {KINDS.filter((k) => perQuarter.get(g.q)?.get(k)).map((k) => (
              <span key={k} className={styles.aqk}>
                <i className={styles.kdot} data-kind={k} aria-hidden="true" />
                {labelFor("history_kind", k)} {perQuarter.get(g.q)?.get(k)}
              </span>
            ))}
          </header>
          <ol>
            {g.rows.map(({ x, i }) => {
              const d = partsOf(x.at);
              return (
                <li key={`${x.at}-${i}`}>
                  <button type="button" className={styles.arow} data-human={human(x)} onClick={() => setOpen(i)}>
                    <span className={styles.adate}>
                      <b>{fill(t("month_day"), { m: d.month, d: d.day })}</b>
                      <small>{d.time}</small>
                    </span>
                    <span className={styles.adot} data-kind={x.kind} title={labelFor("history_kind", x.kind)}>
                      <Icon name={KIND_ICON[x.kind]} size={15} />
                    </span>
                    <span className={styles.atext}>
                      <b>{eventLabel(x.summary)}</b>
                      <small>
                        {actorText(x)} · {labelFor("history_kind", x.kind)}
                        {many ? ` · ${nameOf(x.project_id)}` : ""}
                      </small>
                    </span>
                    <span className={styles.ago} aria-hidden="true">
                      ›
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        </section>
      ))}
      <Pager total={list.length} page={page} pageSize={PAGE} onPage={setPage} />
      <Dialog open={cur !== undefined} title={t("detail_title")} cancelLabel={t("close")} onCancel={() => setOpen(null)}>
        {cur && open !== null ? (
          <div>
            <div className={styles.adhead}>
              <span className={`${styles.adot} ${styles.big}`} data-kind={cur.kind}>
                <Icon name={KIND_ICON[cur.kind]} size={28} />
              </span>
              <div>
                <small>{labelFor("history_kind", cur.kind)}</small>
                <h3>{eventLabel(cur.summary)}</h3>
                <p>{formatDateTime(cur.at)}</p>
              </div>
              <span className={reportStyles.tag}>{human(cur) ? t("d_who_human") : t("d_who_agent")}</span>
            </div>
            <div className={styles.tiles}>
              <div>
                <small>{t("t_asset")}</small>
                <b className={reportStyles.asset}>
                  <AssetThumb type={typeOf(cur.project_id)} /> {nameOf(cur.project_id)}
                </b>
              </div>
              <div>
                <small>{t("t_actor")}</small>
                <b>{actorText(cur)}</b>
              </div>
              <div>
                <small>{t("t_run")}</small>
                <b>{cur.run_no ?? t("none")}</b>
              </div>
              <div>
                <small>{t("t_rules")}</small>
                <b>{cur.rule_version_label ?? t("none")}</b>
              </div>
            </div>
            <div className={styles.adnav}>
              <button type="button" className={reportStyles.btnSmall} disabled={open < 1} onClick={() => setOpen(open - 1)}>
                {t("newer")}
              </button>
              <span>{fill(t("position"), { n: open + 1, total: list.length })}</span>
              <button type="button" className={reportStyles.btnSmall} disabled={open >= list.length - 1} onClick={() => setOpen(open + 1)}>
                {t("older")}
              </button>
            </div>
          </div>
        ) : null}
      </Dialog>
    </>
  );
}

export function HistoryScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const get = (k: string) => params?.get(k) ?? "";
  const setParams = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params?.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    router.replace(`/history${next.size ? `?${next}` : ""}`);
  };
  const asset = get("project");
  const period = get("period");
  const reason = get("reason");
  const status = get("status");
  const [q, setQ] = useState(get("q"));

  const runs = useQuery({ queryKey: ["runs", {}], queryFn: () => api.get("/v1/runs") });
  const reports = useQuery({ queryKey: ["reports", {}], queryFn: () => api.get("/v1/reports") });
  const history = useQuery({ queryKey: ["history", {}], queryFn: () => api.get("/v1/history") });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects", { query: { limit: 500 } }) });
  const project = (pid: string | null | undefined) => projects.data?.items.find((p) => p.id === pid);
  const typeOf = (pid: string | null | undefined): AssetType | undefined => project(pid)?.profile?.asset_type;
  const nameOf = (pid: string | null | undefined) => project(pid)?.name ?? "";

  const allRuns = runs.data?.items ?? [];
  const periods = [...new Set(allRuns.filter((r) => !asset || r.project.id === asset).map(periodOf))];
  const reasons = [...new Set(allRuns.map((r) => r.reason).filter((x) => x != null))];
  const statuses = [...new Set(allRuns.map((r) => r.status))];
  const needle = q.normalize("NFC").trim().toLowerCase();
  const rows = allRuns.filter(
    (r) =>
      (!asset || r.project.id === asset) &&
      (!period || periodOf(r) === period) &&
      (!reason || r.reason === reason) &&
      (!status || r.status === status) &&
      (!needle || [r.run_no, periodOf(r), r.project.name].join(" ").normalize("NFC").toLowerCase().includes(needle)),
  );
  const selected = rows.find((r) => r.id === get("run")) ?? rows[0];
  const reportOf = (rid: string) => (reports.data?.items ?? []).find((x) => x.run_id === rid && x.published && !x.superseded) ?? (reports.data?.items ?? []).find((x) => x.run_id === rid);
  const feed = (history.data?.items ?? []).filter((x) => !asset || x.project_id === asset);

  const assetChips: Chip[] = [
    { value: "", label: t("all_assets"), icon: <span className={reportStyles.fico}><Icon name="layers" size={16} /></span> },
    ...(projects.data?.items ?? []).map((p) => ({ value: p.id, label: p.name, icon: <AssetThumb type={p.profile?.asset_type} /> })),
  ];
  const periodChips: Chip[] = [{ value: "", label: t("all_periods") }, ...periods.map((p) => ({ value: p, label: p }))];

  const columns: readonly Column<RunSummary>[] = [
    {
      key: "run",
      header: t("col_run"),
      render: (r) => (
        <span>
          <button type="button" className={styles.runBtn} onClick={() => setParams({ run: r.id })}>
            {r.run_no}
          </button>
          {r.previous_run_no ? <small className={reportStyles.muted}> ← {r.previous_run_no}</small> : null}
        </span>
      ),
    },
    {
      key: "asset",
      header: t("col_asset"),
      render: (r) => (
        <span className={reportStyles.asset}>
          <AssetThumb type={typeOf(r.project.id)} /> {r.project.name}
        </span>
      ),
    },
    { key: "period", header: t("col_period"), render: periodOf },
    { key: "reason", header: t("col_reason"), render: (r) => (r.reason ? labelFor("check_reason", r.reason) : t("none")) },
    { key: "rules", header: t("col_rules"), render: (r) => r.rules_label ?? t("none") },
    { key: "stage", header: t("col_stage"), render: (r) => stageOf(r.status) },
    { key: "status", header: t("col_status"), render: (r) => <span className={reportStyles.tag}>{labelFor("run_status", r.status)}</span> },
    { key: "at", header: t("col_at"), render: (r) => <span className={reportStyles.nowrap}>{formatDateTime(r.created_at)}</span> },
  ];

  const select = (label: string, value: string, options: readonly { value: string; label: string }[], key: string) => (
    <label>
      {label}
      <select value={value} onChange={(e) => setParams({ [key]: e.target.value, run: "" })}>
        <option value="">{t("all")}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div className={reportStyles.page}>
      <div className={reportStyles.head}>
        <h1>{t("title")}</h1>
        <p className={reportStyles.sub}>{t("intro")}</p>
      </div>
      <FilterBar>
        <ChipRow label={t("f_asset")} chips={assetChips} value={asset} onChange={(v) => setParams({ project: v, period: "", run: "" })} />
        <ChipRow label={t("f_period")} chips={periodChips} value={period} onChange={(v) => setParams({ period: v, run: "" })} />
      </FilterBar>
      <div className={reportStyles.hfbar}>
        {select(t("f_reason"), reason, reasons.map((x) => ({ value: x, label: labelFor("check_reason", x) })), "reason")}
        {select(t("f_status"), status, statuses.map((x) => ({ value: x, label: labelFor("run_status", x) })), "status")}
        <input
          type="search"
          aria-label={t("search")}
          placeholder={t("search")}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onBlur={() => setParams({ q: q.trim() })}
          onKeyDown={(e) => {
            if (e.key === "Enter") setParams({ q: q.trim(), run: "" });
          }}
        />
      </div>
      <section className={reportStyles.panel} aria-labelledby="hist-runs">
        <h2 id="hist-runs">{t("runs_title")}</h2>
        {runs.isPending ? <p role="status">{t("loading")}</p> : null}
        {runs.isError ? (
          <p role="alert" className={reportStyles.error}>
            {t("load_error")}
          </p>
        ) : null}
        {runs.data && rows.length === 0 ? <EmptyBox title={t("runs_empty")} hint={t("runs_empty_hint")} /> : null}
        {runs.data && rows.length > 0 ? <Table columns={columns} rows={rows} rowKey={(r) => r.id} emptyText="" selectedKey={selected?.id} /> : null}
      </section>
      {selected ? <RunDetailPanel key={selected.id} run={selected} runs={allRuns} report={reportOf(selected.id)} assetName={nameOf(selected.project.id) || selected.project.name} type={typeOf(selected.project.id)} /> : null}
      <section className={reportStyles.panel} aria-labelledby="hist-audit">
        <h2 id="hist-audit">{t("audit_title")}</h2>
        {history.isError ? (
          <p role="alert" className={reportStyles.error}>
            {t("load_error")}
          </p>
        ) : null}
        {history.data ? <AuditFeed key={asset} items={feed} many={!asset} nameOf={nameOf} typeOf={typeOf} /> : null}
      </section>
    </div>
  );
}
