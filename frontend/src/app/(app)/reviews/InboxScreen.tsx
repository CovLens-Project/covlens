"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import type { components } from "@covlens/contracts";
import { Table, type Column } from "../../../components/ui";
import { api } from "../../../lib/api";
import { fill } from "../../../lib/format";
import { AssetThumb } from "../projects/AssetThumb";
import { stateOf, t, TONE, type InboxState } from "./format";
import { EmptyBox } from "../reports/EmptyBox";
import reportStyles from "../reports/reports.module.css";
import { PreDecisions } from "./PreDecisions";
import styles from "./inbox.module.css";

type FollowUpRow = components["schemas"]["FollowUpRow"];
type AssetType = components["schemas"]["AssetType"];

// Wireframe v3 fuf: "열림" covers overdue too; "전체" shows closed ones as well.
const STATES = ["open", "overdue", "done", "all"] as const;
type StateFilter = (typeof STATES)[number];
const matches = (f: StateFilter, s: InboxState) => f === "all" || (f === "open" ? s !== "done" : s === f);

export function InboxScreen() {
  const router = useRouter();
  const params = useSearchParams();
  const state = (STATES as readonly string[]).includes(params?.get("state") ?? "") ? (params?.get("state") as StateFilter) : "open";
  const asset = params?.get("project") ?? "";
  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(params?.toString());
    if (v) next.set(k, v);
    else next.delete(k);
    router.replace(`/reviews${next.size ? `?${next}` : ""}`);
  };

  const list = useQuery({ queryKey: ["follow-ups", {}], queryFn: () => api.get("/v1/follow-ups") });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects", { query: { limit: 500 } }) });
  const typeOf = (pid: string): AssetType | undefined => projects.data?.items.find((p) => p.id === pid)?.profile?.asset_type;

  const all = list.data?.items ?? [];
  const assets = new Map(all.map((f) => [f.project.id, f.project.name] as const));
  const rows = all.filter((f) => (!asset || f.project.id === asset) && matches(state, stateOf(f)));

  const columns: readonly Column<FollowUpRow>[] = [
    {
      key: "asset",
      header: t("col_asset"),
      render: (f) => (
        <span className={styles.asset}>
          <AssetThumb type={typeOf(f.project.id)} /> {f.project.name}
        </span>
      ),
    },
    { key: "report", header: t("col_report"), render: (f) => <span className={styles.muted}>{fill(t("report_ref"), { period: f.period_label, version: f.report_version })}</span> },
    { key: "item", header: t("col_item"), render: (f) => <b>{f.title}</b> },
    { key: "owner", header: t("col_owner"), render: (f) => f.owner ?? t("unset") },
    { key: "due", header: t("col_due"), render: (f) => f.due_date ?? t("unset") },
    {
      key: "state",
      header: t("col_status"),
      render: (f) => {
        const s = stateOf(f);
        return (
          <span className={styles.tag} data-tone={TONE[s]}>
            {t(s)}
          </span>
        );
      },
    },
    {
      key: "open",
      header: "",
      render: (f) => (
        <Link className={styles.btnSmall} href={`/reviews/${f.id}`}>
          {t("open_btn")}
        </Link>
      ),
    },
  ];

  return (
    <div className={styles.page}>
      <div className={styles.head}>
        <h1>{t("title")}</h1>
        <p className={styles.sub}>{t("intro")}</p>
      </div>
      <PreDecisions />
      <section className={styles.panel}>
        <div className={reportStyles.hfbar}>
          <label>
            {t("f_status")}
            <select value={state} onChange={(e) => setParam("state", e.target.value === "open" ? "" : e.target.value)}>
              {STATES.map((s) => (
                <option key={s} value={s}>
                  {t(s)}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("f_asset")}
            <select value={asset} onChange={(e) => setParam("project", e.target.value)}>
              <option value="">{t("all")}</option>
              {[...assets].map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        </div>
        {list.isPending ? <p role="status">{t("loading")}</p> : null}
        {list.isError ? (
          <p role="alert" className={styles.error}>
            {t("load_error")}
          </p>
        ) : null}
        {list.data && rows.length === 0 ? <EmptyBox title={t("empty")} hint={t("empty_hint")} /> : null}
        {list.data && rows.length > 0 ? <Table columns={columns} rows={rows} rowKey={(f) => f.id} emptyText="" /> : null}
      </section>
    </div>
  );
}
