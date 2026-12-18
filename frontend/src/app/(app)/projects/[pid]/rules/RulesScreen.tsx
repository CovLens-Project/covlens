"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type { components } from "@covlens/contracts";
import { MappingStatusBadge, Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { fill, groupDecimal, joinUnit, metricName, unitName } from "../../../../../lib/format";
import styles from "../../projects.module.css";
import { ProjectFrame } from "../ProjectHeader";
import { AlertPolicy } from "./AlertPolicy";
import { RuleCards } from "./RuleCards";
import { mappingNoteText } from "./mappingNote";

type RuleStatus = components["schemas"]["RuleStatus"];
type MappingOut = components["schemas"]["MappingOut"];

const r = (key: string) => labelFor("rules", key);
const m = (key: string) => labelFor("mappings", key);

const SUBTABS = ["rules", "mappings", "alert_policy"] as const;
type Subtab = (typeof SUBTABS)[number];
const RULE_STATUSES: readonly RuleStatus[] = ["reused", "pending_approval", "needs_human", "run_approved", "human_revised", "rejected"];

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

const withUnit = (v: string | number | null | undefined, unit: string | null | undefined) => {
  if (v === null || v === undefined) return m("value_missing");
  const text = groupDecimal(v);
  // "date" names the kind of value, not a unit; the date itself says enough.
  if (!unit || unit === "date") return text;
  return joinUnit(text, unitName(unit));
};

// "Does the company's Excel use the same number as the contract?" Counts are a display tally of the stored
// consistency results, not a verdict (D-60). The compare step stores both values as percentages.
function ConsistencyTable({ items }: { items: readonly MappingOut[] }) {
  const rows = items.filter((x) => x.consistency);
  if (rows.length === 0) return null;
  const mismatched = rows.filter((x) => x.consistency?.result === "mismatch").length;
  return (
    <section aria-label={m("consistency_title")} data-testid="mapping-consistency" className={styles.consBox}>
      <p className={styles.consHead}>
        <b>{m("consistency_title")}</b> - {fill(m("consistency_count"), { total: rows.length, differ: mismatched })}
        {mismatched > 0 ? <span className={styles.consPill} data-result="mismatch">{labelFor("finding_consistency", "mismatch")}</span> : null}
      </p>
      <Table
        columns={[
          { key: "metric", header: m("col_item"), render: (x: MappingOut) => <strong>{metricName(x.metric)}</strong> },
          { key: "model", header: m("col_excel_value"), render: (x: MappingOut) => (x.consistency?.model_value != null ? withUnit(x.consistency.model_value, "%") : withUnit(x.value, x.unit)) },
          { key: "contract", header: m("col_contract_value"), render: (x: MappingOut) => withUnit(x.consistency?.contract_value, "%") },
          {
            key: "result",
            header: "",
            render: (x: MappingOut) => (
              <span className={styles.consPill} data-result={x.consistency?.result}>
                {labelFor("finding_consistency", x.consistency?.result === "match" ? "match" : "mismatch")}
              </span>
            ),
          },
        ]}
        rows={rows}
        rowKey={(x) => x.id}
        emptyText={m("empty")}
      />
    </section>
  );
}

function MappingsTable({ pid }: { pid: string }) {
  const list = useQuery({ queryKey: ["mappings", pid], queryFn: () => api.get("/v1/projects/{pid}/mappings", { params: { pid } }) });
  const columns: readonly Column<MappingOut>[] = [
    { key: "metric", header: m("col_metric"), render: (x) => (
        <Link className={styles.link} href={`/projects/${pid}/rules/mappings/${x.id}`}>
          {metricName(x.metric)}
        </Link>
      ),
    },
    { key: "value", header: m("col_value"), render: (x) => withUnit(x.value, x.unit) },
    { key: "cell", header: m("col_cell"), render: (x) => `${x.sheet}!${x.cell}` },
    {
      key: "status",
      header: m("col_status"),
      render: (x) => (
        <span className={styles.row}>
          <MappingStatusBadge status={x.status} />
         
        </span>
      ),
    },
    { key: "note", header: m("col_note"), render: (x) => (x.definition_note ? mappingNoteText(x.definition_note) : <span className={styles.muted}>{m("no_note")}</span>) },
  ];
  const proposed = list.data?.items.filter((x) => x.status === "proposed").length ?? 0;
  return (
    <>
      <div className={styles.panelHeadRow}>
        <h2>{m("check_title")}</h2>
        <span className={styles.row}>
          <span className={styles.reqBadge}>{r("required")}</span>
          {proposed > 0 ? <span className={styles.reqBadge}>{labelFor("rule_status", "pending_approval")} {proposed}</span> : null}
        </span>
      </div>
      {list.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {list.isError ? <ErrorLine error={list.error} /> : null}
      {list.data ? <ConsistencyTable items={list.data.items} /> : null}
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
      {tab === "rules" ? (
        <section className={styles.panel}>
          <div className={styles.panelHeadRow}>
            <h2>{r("approve_title")}</h2>
            <span className={styles.reqBadge}>{r("required")}</span>
          </div>
          <RuleCards pid={pid} status={status} statuses={RULE_STATUSES} onStatus={(s) => setParam("status", s)} />
        </section>
      ) : (
        <section className={styles.panel}>
          {tab === "alert_policy" ? <h2>{r(`subtab_${tab}`)}</h2> : null}
          {tab === "mappings" ? <MappingsTable pid={pid} /> : null}
          {tab === "alert_policy" ? <AlertPolicy pid={pid} /> : null}
        </section>
      )}
    </ProjectFrame>
  );
}
