"use client";

import type { ReactNode } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type { Verdict, components } from "@covlens/contracts";
import {
  Badge,
  FlagBadges,
  Table,
  type Column,
} from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { fill } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import { CoveragePanel, MarketPanel } from "../../RunCoverage";
import { RunFrame, StepNext } from "../../RunFrame";
import runStyles from "../../runs.module.css";
import styles from "./findings.module.css";
import {
  CMP_FILTERS,
  DETAIL_ROW_LIMIT,
  FINDING_TYPES,
  VERDICT_ORDER,
  consistencyLabel,
  diffAgainstPrevious,
  codFacts,
  complianceGap,
  flagsOf,
  marginHours,
  parseCmp,
  parseType,
  parseVerdict,
  show,
  showQuantity,
  t,
} from "./format";

type FindingRow = components["schemas"]["FindingRow"];
type FindingDetail = components["schemas"]["FindingDetail"];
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

function PrevCell({
  row,
  previous,
}: {
  row: FindingRow;
  previous: readonly FindingRow[];
}) {
  const d = diffAgainstPrevious(row, previous);
  if (d.kind === "same")
    return <span className={styles.sub}>{t("prev_same")}</span>;
  if (d.kind === "new")
    return <span className={styles.change}>{t("prev_new")}</span>;
  return (
    <span className={styles.change} data-changed="true">
      {fill(t("prev_changed"), {
        from: labelFor("verdict", d.from),
        to: labelFor("verdict", d.to),
      })}
    </span>
  );
}

const head = (label: string, sub: string) => (
  <>
    {label}
    <small className={styles.thSub}>{sub}</small>
  </>
);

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

  const all = list.data?.items ?? [];
  // FindingRow carries no per-direction values (contract gap, I-35/I-37 candidate), so visible rows also load
  // their detail (05 §2.4). One request per row is unbounded, so only the first DETAIL_ROW_LIMIT rows do;
  // the rest point to the detail screen instead of showing a blank that looks like "no value".
  const loadable = all.slice(0, DETAIL_ROW_LIMIT);
  const details = useQueries({
    queries: loadable.map((r) => ({
      queryKey: ["finding", r.id],
      queryFn: () => api.get("/v1/findings/{fid}", { params: { fid: r.id } }),
    })),
  });
  const detailIndex = new Map(loadable.map((r, i) => [r.id, i]));
  const detailOf = (r: FindingRow) => {
    const i = detailIndex.get(r.id);
    return i === undefined ? undefined : details[i];
  };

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
  function direction(
    r: FindingRow,
    withRetry: boolean,
    pick: (d: FindingDetail) => ReactNode,
  ): ReactNode {
    const q = detailOf(r);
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
    if (!q.data)
      return <span className={styles.sub}>{t("detail_loading")}</span>;
    return pick(q.data);
  }

  const columns: Column<FindingRow>[] = [
    {
      key: "item",
      header: t("col_item"),
      render: (r) => (
        <>
          <strong className={styles.itemTitle}>
            {checkOf.get(r.id) === "unchecked" ? (
              <span
                className={styles.dot}
                role="img"
                aria-label={t("todo_dot")}
              />
            ) : null}
            {rowTitle(r.item_key, r.title)}
          </strong>
          <span className={styles.sub}>
            {(r.rule_titles ?? []).join(" · ")}
          </span>
          {r.flags.length > 0 ? (
            <span className={styles.flags}>
              <FlagBadges flags={flagsOf(r)} />
            </span>
          ) : null}
        </>
      ),
    },
    {
      key: "actual",
      header: head(t("col_actual"), t("col_actual_sub")),
      render: (r) =>
        direction(r, true, (d) =>
          show(codFacts(d)?.actualCod ?? d.compliance?.value),
        ),
    },
    {
      key: "contract",
      header: head(t("col_contract"), t("col_contract_sub")),
      render: (r) =>
        direction(r, false, (d) =>
          show(
            codFacts(d)?.contractCod ??
              d.consistency?.contract_value ??
              d.compliance?.threshold,
          ),
        ),
    },
    {
      key: "model",
      header: head(t("col_model"), t("col_model_sub")),
      render: (r) =>
        direction(r, false, (d) => show(d.consistency?.model_value)),
    },
    {
      key: "consistency",
      header: head(t("col_consistency"), t("col_consistency_sub")),
      render: (r) =>
        direction(r, false, (d) =>
          d.consistency ? (
            <span className={styles.pill} data-result={d.consistency.result}>
              {consistencyLabel(d.consistency.result)}
            </span>
          ) : (
            t("no_value")
          ),
        ),
    },
    {
      key: "compliance",
      header: head(t("col_compliance"), t("col_compliance_sub")),
      render: (r) => (
        <>
          <Badge verdict={r.verdict} inTable />
          {direction(r, false, (d) => {
            const gap = complianceGap(d);
            return gap ? (
              <span className={styles.sub}>
                {[gap, marginHours(d)].filter(Boolean).join(" ")}
              </span>
            ) : null;
          })}
        </>
      ),
    },
    {
      key: "deviation",
      header: head(t("col_deviation"), t("col_deviation_sub")),
      render: (r) =>
        direction(r, false, (d) =>
          d.deviation ? (
            <>
              {showQuantity(d.deviation)}
              {d.deviation.material ? (
                <span className={styles.sub}>{t("material")}</span>
              ) : null}
            </>
          ) : (
            t("no_value")
          ),
        ),
    },
    {
      key: "next_test",
      header: t("col_next_test"),
      render: (r) => (
        <span className={styles.small}>
          {r.next_test_date ?? t("no_value")}
        </span>
      ),
    },
    ...(compare && previous.data
      ? [
          {
            key: "prev",
            header: t("col_prev"),
            render: (r: FindingRow) => (
              <PrevCell row={r} previous={previous.data.items} />
            ),
          },
        ]
      : []),
    {
      key: "detail",
      header: "",
      render: (r) => (
        <>
          {checkOf.get(r.id) !== undefined &&
          checkOf.get(r.id) !== "unchecked" ? (
            <span className={styles.sub}>{t("checked")}</span>
          ) : null}
          <Link
            className={styles.detail}
            href={`/runs/${rid}/findings/${r.id}`}
          >
            {t("detail")} →
          </Link>
        </>
      ),
    },
  ];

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
                {fill(t("heading_sub"), { run_no: run.data.run_no })}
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
            <Table
              columns={columns}
              rows={rows}
              rowKey={(r) => r.id}
              emptyText={all.length === 0 ? t("empty") : t("no_match")}
            />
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
