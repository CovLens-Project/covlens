"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type { Verdict, components } from "@covlens/contracts";
import { Table } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { fill } from "../../../../../lib/format";
import { CoveragePanel, MarketPanel } from "../../RunCoverage";
import { RunFrame, StepNext } from "../../RunFrame";
import runStyles from "../../runs.module.css";
import styles from "./findings.module.css";
import { findingColumns, useFindingDetails } from "./FindingsTable";
import {
  CMP_FILTERS,
  FINDING_TYPES,
  VERDICT_ORDER,
  diffAgainstPrevious,
  isPeripheral,
  parseCmp,
  parseType,
  parseVerdict,
  t,
} from "./format";

type RunDetail = components["schemas"]["RunDetail"];

const TILE_TONE: Partial<Record<Verdict, string>> = {
  caution: styles.tileCaution,
  suspected_breach: styles.tileBreach,
};

// Count tiles (wireframe v3 .qsum): the four verdicts filter the table; excluded and unevaluated only count.
function Summary({
  counts,
  state,
  onPick,
}: {
  counts: RunDetail["counts"];
  state: Verdict | "";
  onPick: (v: Verdict | "") => void;
}) {
  return (
    <div
      className={styles.summary}
      role="group"
      aria-label={t("summary_label")}
    >
      {VERDICT_ORDER.map((v) => (
        <button
          key={v}
          type="button"
          className={`${styles.tile} ${TILE_TONE[v] ?? ""}`}
          data-verdict-count={v}
          aria-pressed={state === v}
          onClick={() => onPick(state === v ? "" : v)}
        >
          <span className={styles.tileNum}>{counts[v]}</span>
          {labelFor("verdict", v)}
        </button>
      ))}
      <div
        className={`${styles.tile} ${styles.tilePlain}`}
        data-count="excluded"
      >
        <span className={styles.tileNum}>{counts.excluded}</span>
        {t("excluded")}
      </div>
      <div
        className={`${styles.tile} ${styles.tilePlain}`}
        data-count="unevaluated"
      >
        <span className={styles.tileNum}>{counts.unevaluated}</span>
        {t("unevaluated")}
      </div>
    </div>
  );
}

// Folded group for rows outside what the run can compute (see isPeripheral). Closed by default.
function Peripheral<R>({
  rows,
  children,
}: {
  rows: R[];
  children: (rows: R[]) => ReactNode;
}) {
  if (rows.length === 0) return null;
  return (
    <details className={styles.fold} data-group="peripheral">
      <summary className={styles.foldHead}>
        {fill(t("peripheral_title"), { count: rows.length })}
        <small className={styles.headingSub}>{t("peripheral_sub")}</small>
      </summary>
      {children(rows)}
    </details>
  );
}

function Excluded({ run }: { run: RunDetail }) {
  const items = run.excluded_items ?? [];
  if (items.length === 0) return null;
  return (
    <>
      <h2 className={styles.asub}>
        {t("excluded_title")}{" "}
        <small className={styles.headingSub}>
          {fill(t("excluded_sub"), { count: items.length })}
        </small>
      </h2>
      <Table
        columns={[
          {
            key: "item",
            header: t("col_item"),
            render: (x) => <strong>{x.title}</strong>,
          },
          {
            key: "rule",
            header: t("col_rule"),
            render: (x) => (x.rule_titles ?? []).join(" · ") || t("no_value"),
          },
          {
            key: "why",
            header: t("col_exclusion"),
            render: (x) => labelFor("item_exclusion_reason", x.reason),
          },
          {
            key: "date",
            header: t("col_next_test"),
            render: (x) => x.due_date ?? t("no_value"),
          },
        ]}
        rows={items}
        rowKey={(x) => x.title}
        emptyText={t("empty")}
      />
    </>
  );
}

export function FindingsScreen({ rid }: { rid: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  // Filters and the comparison switch live in the URL (frontend/CLAUDE.md).
  const type = parseType(search.get("type"));
  const state = parseVerdict(search.get("state"));
  const cmp = parseCmp(search.get("cmp"));
  const compare = search.get("compare") === "1";
  const inputSetId = search.get("input_set_id") ?? "";

  function setParam(key: string, value: string) {
    const next = new URLSearchParams(search.toString());
    if (value === "") next.delete(key);
    else next.set(key, value);
    const qs = next.toString();
    router.replace(qs === "" ? pathname : `${pathname}?${qs}`);
  }

  const run = useQuery({
    queryKey: ["run", rid],
    queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }),
  });
  const list = useQuery({
    queryKey: ["findings", rid, inputSetId, type, state],
    queryFn: () =>
      api.get("/v1/runs/{rid}/findings", {
        params: { rid },
        query: {
          input_set_id: inputSetId === "" ? undefined : inputSetId,
          type: type === "" ? undefined : type,
          state: state === "" ? undefined : state,
        },
      }),
  });
  const checklist = useQuery({
    queryKey: ["checklist", rid],
    queryFn: () => api.get("/v1/runs/{rid}/checklist", { params: { rid } }),
  });
  const parentId = run.data?.parent_run_id ?? null;
  // The contract has no list of earlier input sets, so the previous round is the parent run (RunDetail.parent_run_id).
  const parent = useQuery({
    queryKey: ["run", parentId],
    enabled: parentId !== null,
    queryFn: () =>
      api.get("/v1/runs/{rid}", { params: { rid: parentId ?? "" } }),
  });
  const previous = useQuery({
    queryKey: ["findings", parentId, "", "", ""],
    enabled: compare && parentId !== null,
    queryFn: () =>
      api.get("/v1/runs/{rid}/findings", { params: { rid: parentId ?? "" } }),
  });

  const listed = list.data?.items ?? [];
  // Core rows first, so the detail requests (capped below) go to the rows a reviewer reads first.
  const all = [
    ...listed.filter((r) => !isPeripheral(r)),
    ...listed.filter((r) => isPeripheral(r)),
  ];
  // FindingRow carries no per-direction values (contract gap, I-35/I-37 candidate), so visible rows also load
  // their detail (05 §2.4). One request per row is unbounded, so only the first DETAIL_ROW_LIMIT rows do;
  // the rest point to the detail screen instead of showing a blank that looks like "no value".
  const detailOf = useFindingDetails(all);

  const rows = all.filter((r) => {
    if (cmp === "") return true;
    if (cmp === "changed")
      return (
        previous.data !== undefined &&
        diffAgainstPrevious(r, previous.data.items).kind !== "same"
      );
    const d = detailOf(r)?.data;
    if (!d) return false;
    return cmp === "mismatch"
      ? d.consistency?.result === "mismatch"
      : d.deviation?.material === true;
  });
  const checkOf = new Map(
    (checklist.data?.items ?? []).map((c) => [c.finding_id, c.status]),
  );

  // Loading, failure and "beyond the limit" each get their own text so none reads as an empty value.

  const columns = findingColumns({ rid, detailOf, checkOf, compare, previous: previous.data });

  const allChecked =
    checklist.data?.all_checked === true && (checklist.data.total ?? 0) > 0;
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
          <p className={styles.intro}>
            <strong>{t("intro_title")}</strong>
            <span>{t("lead")}</span>
          </p>
          <div className={runStyles.panelHead}>
            <h1 className={styles.heading}>
              {t("title")}{" "}
              <span className={styles.headingSub}>
                {t("heading_sub")}
              </span>
            </h1>
            {parentId !== null ? (
              <div
                className={runStyles.row}
                role="group"
                aria-label={t("run_switch_label")}
              >
                <Link
                  className={runStyles.link}
                  href={`/runs/${parentId}/findings`}
                >
                  {fill(t("view_prev"), {
                    run_no: parent.data?.run_no ?? parentId,
                  })}
                </Link>
                <button
                  type="button"
                  className={styles.compare}
                  aria-pressed={compare}
                  onClick={() => setParam("compare", compare ? "" : "1")}
                >
                  {compare
                    ? t("compare_off")
                    : fill(t("compare_on"), {
                        run_no: parent.data?.run_no ?? parentId,
                      })}
                </button>
              </div>
            ) : null}
          </div>
          <div className={styles.sumRow}>
            <Summary
              counts={run.data.counts}
              state={state}
              onPick={(v) => setParam("state", v)}
            />
            <div className={styles.filters}>
              <label>
                {t("filter_type")}
                <select
                  value={type}
                  onChange={(e) => setParam("type", e.target.value)}
                >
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
                <select
                  value={cmp}
                  onChange={(e) => setParam("cmp", e.target.value)}
                >
                  <option value="">{t("filter_all")}</option>
                  {CMP_FILTERS.filter(
                    (c) => c !== "changed" || (compare && parentId !== null),
                  ).map((c) => (
                    <option key={c} value={c}>
                      {t(`cmp_${c}`)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </div>
          {list.isPending ? <p role="status">{t("loading")}</p> : null}
          {list.isError ? (
            <p role="alert" className={runStyles.error}>
              {list.error instanceof ApiError
                ? list.error.message
                : t("load_error")}
            </p>
          ) : null}
          {list.data ? (
            <>
              <Table
                alignTop
                columns={columns}
                rows={rows.filter((r) => !isPeripheral(r))}
                rowKey={(r) => r.id}
                emptyText={
                  all.length === 0
                    ? t("empty")
                    : rows.length === 0
                      ? t("no_match")
                      : t("core_empty")
                }
              />
              <Peripheral rows={rows.filter((r) => isPeripheral(r))}>
                {(items) => (
                  <Table
                    alignTop
                    columns={columns}
                    rows={items}
                    rowKey={(r) => r.id}
                    emptyText={t("no_match")}
                  />
                )}
              </Peripheral>
            </>
          ) : null}
          <Excluded run={run.data} />
        </section>
      ) : null}
      {run.data ? (
        <>
          <CoveragePanel rid={rid} />
          <MarketPanel
            rid={rid}
            unavailable={run.data.warnings.some(
              (w) => w.code === "market_unavailable",
            )}
          />
        </>
      ) : null}
      {run.data ? (
        allChecked ? (
          <StepNext
            note={t("next_checklist_done")}
            href={`/runs/${rid}/review/decide`}
            action={t("go_publish")}
          />
        ) : (
          <StepNext
            note={t("next_checklist")}
            href={`/runs/${rid}/review`}
            action={t("go_checklist")}
          />
        )
      ) : null}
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
