"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type { components } from "@covlens/contracts";
import { Badge, MappingStatusBadge, RuleStatusBadge, Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import styles from "../../projects.module.css";
import { ProjectFrame } from "../ProjectHeader";
import { authorLabel, formatThreshold } from "./format";

type RuleVersionOut = components["schemas"]["RuleVersionOut"];
type RuleStatus = components["schemas"]["RuleStatus"];
type MappingOut = components["schemas"]["MappingOut"];

const r = (key: string) => labelFor("rules", key);
const m = (key: string) => labelFor("mappings", key);

const SUBTABS = ["rules", "mappings", "alert_policy"] as const;
type Subtab = (typeof SUBTABS)[number];
const RULE_STATUSES: readonly RuleStatus[] = ["reused", "pending_approval", "needs_human", "run_approved", "human_revised"];

function parseSubtab(raw: string | null): Subtab {
  return SUBTABS.find((s) => s === raw) ?? "rules";
}

function parseStatus(raw: string | null): RuleStatus | "" {
  return RULE_STATUSES.find((s) => s === raw) ?? "";
}

function ErrorLine({ error }: { error: Error }) {
  return (
    <p role="alert" className={styles.error}>
      {error instanceof ApiError ? error.message : labelFor("projects", "load_error")}
    </p>
  );
}

function RulesTable({ pid, status }: { pid: string; status: RuleStatus | "" }) {
  // The filter goes to the server (05 §2.3), so the list is never filtered client-side.
  const list = useQuery({
    queryKey: ["rules", pid, status],
    queryFn: () => api.get("/v1/projects/{pid}/rules", { params: { pid }, query: { status: status === "" ? undefined : status } }),
  });
  const columns: readonly Column<RuleVersionOut>[] = [
    {
      key: "slot",
      header: r("col_slot"),
      render: (x) => (
        <Link className={styles.link} href={`/projects/${pid}/rules/${x.id}`}>
          {x.slot_key}
        </Link>
      ),
    },
    { key: "metric", header: r("col_metric"), render: (x) => x.metric },
    { key: "condition", header: r("col_condition"), render: (x) => `${x.comparator} ${formatThreshold(x.threshold)}` },
    { key: "formula", header: r("col_formula"), render: (x) => x.formula_id ?? <span className={styles.muted}>{r("no_formula")}</span> },
    {
      key: "status",
      header: r("col_status"),
      render: (x) => (
        <span className={styles.row}>
          <RuleStatusBadge status={x.status} />
          {x.is_mock ? <Badge flag="mock" /> : null}
        </span>
      ),
    },
    { key: "author", header: r("col_author"), render: (x) => authorLabel(x.author) },
  ];
  return (
    <>
      {list.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {list.isError ? <ErrorLine error={list.error} /> : null}
      {list.data ? <Table columns={columns} rows={list.data.items} rowKey={(x) => x.id} emptyText={r("empty")} /> : null}
    </>
  );
}

function MappingsTable({ pid }: { pid: string }) {
  const list = useQuery({ queryKey: ["mappings", pid], queryFn: () => api.get("/v1/projects/{pid}/mappings", { params: { pid } }) });
  const columns: readonly Column<MappingOut>[] = [
    { key: "metric", header: m("col_metric"), render: (x) => x.metric },
    { key: "cell", header: m("col_cell"), render: (x) => `${x.sheet}!${x.cell}` },
    {
      key: "status",
      header: m("col_status"),
      render: (x) => (
        <span className={styles.row}>
          <MappingStatusBadge status={x.status} />
          {x.is_mock ? <Badge flag="mock" /> : null}
        </span>
      ),
    },
    { key: "note", header: m("col_note"), render: (x) => x.definition_note ?? <span className={styles.muted}>{m("no_note")}</span> },
  ];
  return (
    <>
      {list.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {list.isError ? <ErrorLine error={list.error} /> : null}
      {list.data ? <Table columns={columns} rows={list.data.items} rowKey={(x) => x.id} emptyText={m("empty")} /> : null}
    </>
  );
}

export function RulesScreen({ pid }: { pid: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  // Sub-tab and status filter live in the URL (frontend/CLAUDE.md).
  const tab = parseSubtab(search.get("tab"));
  const status = parseStatus(search.get("status"));

  function setParam(key: "tab" | "status", value: string) {
    const next = new URLSearchParams(search.toString());
    if (key === "tab") next.delete("status");
    if (value === "") next.delete(key);
    else next.set(key, value);
    const qs = next.toString();
    router.replace(qs === "" ? pathname : `${pathname}?${qs}`);
  }

  return (
    <ProjectFrame pid={pid} active="rules">
      <div className={`${styles.row} ${styles.subtabs}`} role="group" aria-label={r("subtabs_label")}>
        {SUBTABS.map((s) => (
          <button key={s} type="button" className={`${styles.pill} ${s === tab ? styles.pillActive : ""}`} aria-pressed={s === tab} onClick={() => setParam("tab", s === "rules" ? "" : s)}>
            {r(`subtab_${s}`)}
          </button>
        ))}
      </div>
      <section className={styles.panel}>
        <h2>{r(`subtab_${tab}`)}</h2>
        {tab === "rules" ? (
          <>
            <div className={styles.row} role="group" aria-label={r("status_filter")}>
              <span className={styles.muted}>{r("status_filter")}</span>
              <button type="button" className={`${styles.pill} ${status === "" ? styles.pillActive : ""}`} aria-pressed={status === ""} onClick={() => setParam("status", "")}>
                {r("status_all")}
              </button>
              {RULE_STATUSES.map((s) => (
                <button key={s} type="button" className={`${styles.pill} ${status === s ? styles.pillActive : ""}`} aria-pressed={status === s} onClick={() => setParam("status", s)}>
                  {labelFor("rule_status", s)}
                </button>
              ))}
            </div>
            <RulesTable pid={pid} status={status} />
          </>
        ) : null}
        {tab === "mappings" ? <MappingsTable pid={pid} /> : null}
        {tab === "alert_policy" ? <p className={styles.muted}>{r("alert_policy_soon")}</p> : null}
      </section>
    </ProjectFrame>
  );
}
