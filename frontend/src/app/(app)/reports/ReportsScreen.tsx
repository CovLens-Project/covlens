"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { LABELS_KO, type components } from "@covlens/contracts";
import { Icon, Table, type Column } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { fill, formatDateTime, joinMeta, periodText } from "../../../lib/format";
import { rowTitle } from "../../../lib/rowTitle";
import { marketLines } from "../runs/MarketItems";
import { AssetThumb } from "../projects/AssetThumb";
import { EmptyBox } from "./EmptyBox";
import { PublicationDoc, PublicationExtras, ReportDoc } from "./PublicationBody";
import { ChipRow, FilterBar, type Chip } from "./FilterBar";
import styles from "./reports.module.css";

type ReportListItem = components["schemas"]["ReportListItem"];
type Publication = components["schemas"]["Publication"];
type AssetType = components["schemas"]["AssetType"];

const t = (key: string) => labelFor("report_list", key);

// Wireframe v3 repList status: a draft until published; a published version is "previous" once a later one exists.
type ReportState = "draft" | "published" | "superseded";
const stateOf = (r: ReportListItem): ReportState => (!r.published ? "draft" : r.superseded ? "superseded" : "published");
const keyOf = (r: ReportListItem) => (r.publication_id ? `pub:${r.publication_id}` : `draft:${r.run_id}`);
const periodOf = (r: ReportListItem) => r.period_label ?? "";

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] ?? c);

// Internal download: the issued text as a standalone HTML file, built in the browser from what is on screen.
// No file leaves through the API (CLAUDE.md 보안: no original-file download endpoint).
function download(p: Publication) {
  const name = p.project?.name ?? "";
  const period = p.period_label ?? "";
  const body = p.cause_report.map((s) => `<h2>${esc(rowTitle(s.key, s.title))}</h2><ul>${s.sentences.map((x) => `<li>${esc(x.text)}</li>`).join("")}</ul>`).join("");
  // Same lines as the screen's market section; omitted when the bundle has none (old publications carry null).
  const market = p.market ?? [];
  const marketHtml =
    market.length === 0
      ? ""
      : `<h2>${esc(LABELS_KO.publication.market_title)}</h2><p>${esc(LABELS_KO.publication.market_note)}</p>${market
          .map((i) => {
            const l = marketLines(i);
            return `<h3>${esc(l.name)}</h3><p>${esc(l.detail)}</p><ul>${l.stats.map((x) => `<li>${esc(x)}</li>`).join("")}</ul><p>${esc(l.source)}</p><p>${esc(l.attribution)}</p>`;
          })
          .join("")}`;
  const html = `<!doctype html><meta charset="utf-8"><title>${esc(t("file_title"))} v${p.version}</title><h1>${esc(name)}</h1><p>${esc(period)} · v${p.version} · ${esc(formatDateTime(p.published_at))}</p>${body}${marketHtml}`;
  const url = URL.createObjectURL(new Blob([html], { type: "text/html" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `${name}_${period}_v${p.version}.html`.replace(/[\\/:*?"<>|\s]+/g, "_");
  a.click();
  // Revoke after the click has handed the blob to the download, not before.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function PublicationPanel({ pubid, onSelect }: { pubid: string; onSelect: (key: string) => void }) {
  const q = useQuery({ queryKey: ["publication", pubid], queryFn: () => api.get("/v1/publications/{pubid}", { params: { pubid } }) });
  if (q.isPending) return <p role="status">{t("loading")}</p>;
  if (q.isError) return <p role="alert" className={styles.error}>{t("load_error")}</p>;
  const p = q.data;
  const name = p.project?.name ?? "";
  return (
    <section className={styles.panel} aria-labelledby="rep-preview">
      <h2 id="rep-preview">{fill(t("pub_title"), { version: p.version })}</h2>
      <p className={styles.meta}>{joinMeta([name, p.period_label && periodText({ period_label: p.period_label }), p.run_no, fill(t("approved_at"), { at: formatDateTime(p.published_at) })])}</p>
      <div className={styles.rpv}>
        <div>
          <PublicationDoc pub={p} />
          <PublicationExtras pub={p} />
        </div>
        <div className={styles.side}>
          <button type="button" className={styles.primary} onClick={() => download(p)}>
            {t("download")}
          </button>
          <Link className={styles.btnSmall} href={`/publications/${p.id}`}>
            {LABELS_KO.publication.open_page}
          </Link>
          <Link className={styles.btnSmall} href={`/history?run=${p.run_id}`}>
            {t("related_run")}
          </Link>
          <Link className={styles.btnSmall} href={`/runs/${p.run_id}/audit`}>
            {LABELS_KO.publication.audit_link}
          </Link>
          {p.previous_publication_id && p.previous_version ? (
            <button type="button" className={styles.btnSmall} onClick={() => onSelect(`pub:${p.previous_publication_id}`)}>
              {fill(t("prev_version"), { version: p.previous_version })}
            </button>
          ) : null}
          <small className={styles.muted}>{t("no_external")}</small>
        </div>
      </div>
    </section>
  );
}

function DraftPanel({ row }: { row: ReportListItem }) {
  const q = useQuery({ queryKey: ["report-draft", row.run_id], queryFn: () => api.get("/v1/runs/{rid}/report-draft", { params: { rid: row.run_id } }) });
  const name = row.project?.name ?? "";
  return (
    <section className={styles.panel} aria-labelledby="rep-preview">
      <h2 id="rep-preview">
        {fill(t("draft_title"), { run: row.run_no })}{" "}
        <span className={styles.tag} data-tone="warn">
          {t("draft_tag")}
        </span>
      </h2>
      <p className={styles.meta}>{joinMeta([name, periodOf(row), t("draft_note")])}</p>
      <div className={styles.rpv}>
        {q.data ? <ReportDoc name={name} period={periodOf(row)} date={null} sections={q.data.sections} /> : q.isError ? <p role="alert" className={styles.error}>{t("draft_error")}</p> : <p role="status">{t("loading")}</p>}
        <div className={styles.side}>
          <Link className={styles.primary} href={`/runs/${row.run_id}/review/decide`}>
            {t("go_publish")}
          </Link>
          <small className={styles.muted}>{t("draft_note")}</small>
        </div>
      </div>
    </section>
  );
}

export function ReportsScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const get = (k: string) => params?.get(k) ?? "";
  const setParams = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params?.toString());
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    router.replace(`/reports${next.size ? `?${next}` : ""}`);
  };
  const asset = get("project");
  const period = get("period");
  const state = get("state");

  const list = useQuery({ queryKey: ["reports", {}], queryFn: () => api.get("/v1/reports") });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects", { query: { limit: 500 } }) });
  const typeOf = (pid: string): AssetType | undefined => projects.data?.items.find((p) => p.id === pid)?.profile?.asset_type;

  const all = list.data?.items ?? [];
  // Periods come from the chosen asset only (wireframe v3: 기간은 고른 자산의 것만).
  const periods = [...new Set(all.filter((r) => !asset || r.project_id === asset).map(periodOf).filter(Boolean))];
  const rows = all.filter((r) => (!asset || r.project_id === asset) && (!period || periodOf(r) === period) && (!state || stateOf(r) === state));
  const selected = rows.find((r) => keyOf(r) === get("sel")) ?? all.find((r) => keyOf(r) === get("sel")) ?? rows.find((r) => r.published);

  const assetChips: Chip[] = [
    { value: "", label: t("all_assets"), icon: <span className={styles.fico}><Icon name="layers" size={16} /></span> },
    ...(projects.data?.items ?? []).map((p) => ({ value: p.id, label: p.name, icon: <AssetThumb type={p.profile?.asset_type} /> })),
  ];
  const periodChips: Chip[] = [{ value: "", label: t("all_periods") }, ...periods.map((p) => ({ value: p, label: p }))];
  const stateChips: Chip[] = [{ value: "", label: t("all") }, ...(["draft", "published", "superseded"] as const).map((s) => ({ value: s, label: t(`state_${s}`) }))];

  const columns: readonly Column<ReportListItem>[] = [
    {
      key: "asset",
      header: t("col_asset"),
      render: (r) => (
        <span className={styles.asset}>
          <AssetThumb type={typeOf(r.project_id)} /> {r.project?.name ?? ""}
        </span>
      ),
    },
    { key: "period", header: t("col_period"), render: (r) => periodOf(r) || t("none") },
    { key: "kind", header: t("col_kind"), render: (r) => (r.reason ? labelFor("check_reason", r.reason) : "") },
    {
      key: "run",
      header: t("col_run"),
      render: (r) => (
        <span>
          <b>{r.run_no}</b>
          {r.version ? ` · v${r.version}` : ""}
        </span>
      ),
    },
    { key: "state", header: t("col_state"), render: (r) => <span className={styles.tag} data-tone={stateOf(r) === "draft" ? "warn" : undefined}>{t(`state_${stateOf(r)}`)}</span> },
    {
      key: "at",
      header: t("col_at"),
      render: (r) =>
        r.published_at ? (
          <span>
            <span className={styles.nowrap}>{formatDateTime(r.published_at)}</span>
            <div className={`${styles.small} ${styles.muted}`}>{r.published_by_name ?? t("auto")}</div>
          </span>
        ) : (
          "-"
        ),
    },
    {
      key: "open",
      header: "",
      render: (r) => (
        <button type="button" className={styles.btnSmall} onClick={() => setParams({ sel: keyOf(r) })}>
          {r.published ? t("view") : t("view_draft")}
        </button>
      ),
    },
  ];

  return (
    <div className={styles.page}>
      <div className={styles.head}>
        <h1>{t("title")}</h1>
        <p className={styles.sub}>{t("intro")}</p>
      </div>
      <FilterBar>
        <ChipRow label={t("f_asset")} chips={assetChips} value={asset} onChange={(v) => setParams({ project: v, period: "", sel: "" })} />
        <ChipRow label={t("f_period")} chips={periodChips} value={period} onChange={(v) => setParams({ period: v, sel: "" })} />
        <ChipRow label={t("f_state")} chips={stateChips} value={state} onChange={(v) => setParams({ state: v, sel: "" })} />
      </FilterBar>
      <section className={styles.panel} aria-labelledby="rep-list">
        <h2 id="rep-list">{t("list_title")}</h2>
        {list.isPending ? <p role="status">{t("loading")}</p> : null}
        {list.isError ? (
          <p role="alert" className={styles.error}>
            {t("load_error")}
          </p>
        ) : null}
        {list.data && rows.length === 0 ? <EmptyBox title={t("empty")} hint={t("empty_hint")} /> : null}
        {list.data && rows.length > 0 ? <Table columns={columns} rows={rows} rowKey={keyOf} emptyText="" selectedKey={selected ? keyOf(selected) : undefined} /> : null}
      </section>
      {selected?.publication_id ? <PublicationPanel key={selected.publication_id} pubid={selected.publication_id} onSelect={(sel) => setParams({ sel, state: "", period: "" })} /> : null}
      {selected && !selected.published ? <DraftPanel key={selected.run_id} row={selected} /> : null}
    </div>
  );
}
