"use client";

import type { ReactNode } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type { Verdict, components } from "@covlens/contracts";
import { Badge, FlagBadges, Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { fill } from "../../../../../lib/format";
import { RunFrame } from "../../RunFrame";
import runStyles from "../../runs.module.css";
import styles from "./findings.module.css";
import { COUNTED_FLAGS, DETAIL_ROW_LIMIT, FINDING_TYPES, VERDICT_ORDER, consistencyLabel, diffAgainstPrevious, flagsOf, parseType, parseVerdict, show, showQuantity, t } from "./format";

type FindingRow = components["schemas"]["FindingRow"];
type FindingDetail = components["schemas"]["FindingDetail"];
type RunDetail = components["schemas"]["RunDetail"];

const TILE_TONE: Partial<Record<Verdict, string>> = { caution: styles.tileCaution, suspected_breach: styles.tileBreach };

function Summary({ counts }: { counts: RunDetail["counts"] }) {
  return (
    <div className={styles.summaryRow}>
      <div className={styles.summary} role="group" aria-label={t("summary_label")}>
        {VERDICT_ORDER.map((v) => (
          <div key={v} className={`${styles.tile} ${TILE_TONE[v] ?? ""}`} data-verdict-count={v}>
            <span className={styles.tileNum}>{counts[v]}</span>
            {labelFor("verdict", v)}
          </div>
        ))}
      </div>
      <div className={styles.summary} role="group" aria-label={t("flags_summary_label")}>
        {COUNTED_FLAGS.map((f) => (
          <div key={f} className={styles.tile} data-flag-count={f}>
            <span className={styles.tileNum}>{counts[f]}</span>
            {labelFor("flag", f)}
          </div>
        ))}
      </div>
    </div>
  );
}

function PrevCell({ row, previous }: { row: FindingRow; previous: readonly FindingRow[] }) {
  const d = diffAgainstPrevious(row, previous);
  if (d.kind === "same") return <span className={styles.sub}>{t("prev_same")}</span>;
  if (d.kind === "new") return <span className={styles.change}>{t("prev_new")}</span>;
  return (
    <span className={styles.change} data-changed="true">
      {fill(t("prev_changed"), { from: labelFor("verdict", d.from), to: labelFor("verdict", d.to) })}
    </span>
  );
}

export function FindingsScreen({ rid }: { rid: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  // Filters and the comparison switch live in the URL (frontend/CLAUDE.md).
  const type = parseType(search.get("type"));
  const state = parseVerdict(search.get("state"));
  const compare = search.get("compare") === "1";
  const inputSetId = search.get("input_set_id") ?? "";

  function setParam(key: string, value: string) {
    const next = new URLSearchParams(search.toString());
    if (value === "") next.delete(key);
    else next.set(key, value);
    const qs = next.toString();
    router.replace(qs === "" ? pathname : `${pathname}?${qs}`);
  }

  const run = useQuery({ queryKey: ["run", rid], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }) });
  const list = useQuery({
    queryKey: ["findings", rid, inputSetId, type, state],
    queryFn: () =>
      api.get("/v1/runs/{rid}/findings", {
        params: { rid },
        query: { input_set_id: inputSetId === "" ? undefined : inputSetId, type: type === "" ? undefined : type, state: state === "" ? undefined : state },
      }),
  });
  const parentId = run.data?.parent_run_id ?? null;
  // The contract has no list of earlier input sets, so the previous round is the parent run (RunDetail.parent_run_id).
  const parent = useQuery({
    queryKey: ["run", parentId],
    enabled: parentId !== null,
    queryFn: () => api.get("/v1/runs/{rid}", { params: { rid: parentId ?? "" } }),
  });
  const previous = useQuery({
    queryKey: ["findings", parentId, "", "", ""],
    enabled: compare && parentId !== null,
    queryFn: () => api.get("/v1/runs/{rid}/findings", { params: { rid: parentId ?? "" } }),
  });

  const rows = list.data?.items ?? [];
  // FindingRow carries no per-direction values (contract gap, I-35/I-37 candidate), so visible rows also load
  // their detail (05 §2.4). One request per row is unbounded, so only the first DETAIL_ROW_LIMIT rows do;
  // the rest point to the detail screen instead of showing a blank that looks like "no value".
  const loadable = rows.slice(0, DETAIL_ROW_LIMIT);
  const details = useQueries({ queries: loadable.map((r) => ({ queryKey: ["finding", r.id], queryFn: () => api.get("/v1/findings/{fid}", { params: { fid: r.id } }) })) });
  const detailIndex = new Map(loadable.map((r, i) => [r.id, i]));

  // Loading, failure and "beyond the limit" each get their own text so none reads as an empty value.
  function direction(r: FindingRow, withRetry: boolean, pick: (d: FindingDetail) => ReactNode): ReactNode {
    const i = detailIndex.get(r.id);
    const q = i === undefined ? undefined : details[i];
    if (!q) return <span className={styles.sub}>{t("detail_over_limit")}</span>;
    if (q.isError)
      return (
        <span role="alert" className={runStyles.error}>
          {t("detail_error")}
          {withRetry ? (
            <button type="button" onClick={() => void q.refetch()}>
              {t("detail_retry")}
            </button>
          ) : null}
        </span>
      );
    if (!q.data) return <span className={styles.sub}>{t("detail_loading")}</span>;
    return pick(q.data);
  }

  const columns: Column<FindingRow>[] = [
    {
      key: "item",
      header: t("col_item"),
      render: (r) => (
        <>
          <strong>{r.title}</strong>
          <span className={styles.sub}>{r.item_key}</span>
        </>
      ),
    },
    { key: "contract", header: t("col_contract"), render: (r) => direction(r, true, (d) => show(d.consistency?.contract_value ?? d.compliance?.threshold)) },
    { key: "model", header: t("col_model"), render: (r) => direction(r, false, (d) => show(d.consistency?.model_value)) },
    { key: "actual", header: t("col_actual"), render: (r) => direction(r, false, (d) => show(d.compliance?.value)) },
    { key: "consistency", header: t("col_consistency"), render: (r) => direction(r, false, (d) => (d.consistency ? consistencyLabel(d.consistency.result) : t("no_value"))) },
    { key: "compliance", header: t("col_compliance"), render: (r) => direction(r, false, (d) => showQuantity(d.compliance?.margin)) },
    {
      key: "deviation",
      header: t("col_deviation"),
      render: (r) => direction(r, false, (d) => (d.deviation ? `${showQuantity(d.deviation)}${d.deviation.material ? ` · ${t("material")}` : ""}` : t("no_value"))),
    },
    { key: "verdict", header: t("col_verdict"), render: (r) => <Badge verdict={r.verdict} inTable /> },
    {
      key: "flags",
      header: t("col_flags"),
      render: (r) => (
        <span className={styles.flags}>
          <FlagBadges flags={flagsOf(r)} />
        </span>
      ),
    },
    ...(compare && previous.data ? [{ key: "prev", header: t("col_prev"), render: (r: FindingRow) => <PrevCell row={r} previous={previous.data.items} /> }] : []),
    {
      key: "detail",
      header: "",
      render: (r) => (
        <Link className={styles.detail} href={`/runs/${rid}/findings/${r.id}`}>
          {t("detail")} →
        </Link>
      ),
    },
  ];

  const content = (
    <>
      {run.isPending ? <p role="status">{t("loading")}</p> : null}
      {run.isError ? (
        <p role="alert" className={runStyles.error}>
          {run.error instanceof ApiError ? run.error.message : t("load_error")}
        </p>
      ) : null}
      {run.data ? (
        <section className={runStyles.panel}>
          <div className={runStyles.head}>
            <h1 className={styles.heading}>
              {t("title")} <span className={styles.headingSub}>{run.data.project.name} · {run.data.run_no}</span>{" "}
              {run.data.is_mock ? <Badge flag="mock" /> : null}
            </h1>
            {parentId !== null ? (
              <div className={runStyles.row} role="group" aria-label={t("run_switch_label")}>
                <Link className={runStyles.link} href={`/runs/${parentId}/findings`}>
                  {fill(t("view_prev"), { run_no: parent.data?.run_no ?? parentId })}
                </Link>
                <button type="button" className={styles.compare} aria-pressed={compare} onClick={() => setParam("compare", compare ? "" : "1")}>
                  {compare ? t("compare_off") : fill(t("compare_on"), { run_no: parent.data?.run_no ?? parentId })}
                </button>
              </div>
            ) : null}
          </div>
          <p className={styles.lead}>{t("lead")}</p>
          <Summary counts={run.data.counts} />
          <div className={styles.filters}>
            <label>
              {t("filter_type")}
              <select value={type} onChange={(e) => setParam("type", e.target.value)}>
                <option value="">{t("filter_all")}</option>
                {FINDING_TYPES.map((x) => (
                  <option key={x} value={x}>
                    {t(`type_${x}`)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("filter_state")}
              <select value={state} onChange={(e) => setParam("state", e.target.value)}>
                <option value="">{t("filter_all")}</option>
                {VERDICT_ORDER.map((v) => (
                  <option key={v} value={v}>
                    {labelFor("verdict", v)}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </section>
      ) : null}
      <section className={runStyles.panel}>
        {list.isPending ? <p role="status">{t("loading")}</p> : null}
        {list.isError ? (
          <p role="alert" className={runStyles.error}>
            {list.error instanceof ApiError ? list.error.message : t("load_error")}
          </p>
        ) : null}
        {list.data ? <Table columns={columns} rows={rows} rowKey={(r) => r.id} emptyText={t("empty")} /> : null}
      </section>
    </>
  );
  return run.data ? (
    <RunFrame run={run.data} current="findings">
      {content}
    </RunFrame>
  ) : (
    <div className={runStyles.page}>{content}</div>
  );
}
