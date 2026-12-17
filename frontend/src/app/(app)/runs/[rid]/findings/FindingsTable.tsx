import type { ReactNode } from "react";
import { useQueries, type UseQueryResult } from "@tanstack/react-query";
import Link from "next/link";
import type { components } from "@covlens/contracts";
import { Badge, FlagBadges, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { fill } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import runStyles from "../../runs.module.css";
import styles from "./findings.module.css";
import { DETAIL_ROW_LIMIT, codFacts, complianceGap, consistencyLabel, diffAgainstPrevious, flagsOf, marginHours, showQuantity, t, valueShower } from "./format";

type FindingRow = components["schemas"]["FindingRow"];
type FindingDetail = components["schemas"]["FindingDetail"];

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


// FindingRow carries no per-direction values (contract gap, I-35/I-37 candidate), so visible rows also load
// their detail (05 §2.4). One request per row is unbounded, so only the first DETAIL_ROW_LIMIT rows do;
// the rest point to the detail screen instead of showing a blank that looks like "no value".
export function useFindingDetails(all: readonly FindingRow[]) {
  const loadable = all.slice(0, DETAIL_ROW_LIMIT);
  const details = useQueries({
    queries: loadable.map((r) => ({
      queryKey: ["finding", r.id],
      queryFn: () => api.get("/v1/findings/{fid}", { params: { fid: r.id } }),
    })),
  });
  const detailIndex = new Map(loadable.map((r, i) => [r.id, i]));
  return (r: FindingRow): UseQueryResult<FindingDetail> | undefined => {
    const i = detailIndex.get(r.id);
    return i === undefined ? undefined : details[i];
  };
}

// The verdict table's columns, shared by the run's judgment screen and the asset's results tab so both show the same
// direction values from the same API.
export function findingColumns({
  rid,
  detailOf,
  checkOf,
  compare = false,
  previous,
}: {
  rid: string;
  detailOf: (r: FindingRow) => UseQueryResult<FindingDetail> | undefined;
  checkOf: ReadonlyMap<string, string>;
  compare?: boolean;
  previous?: { items: readonly FindingRow[] };
}): Column<FindingRow>[] {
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


  return [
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
          <span className={styles.desc}>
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
          valueShower(d)(codFacts(d)?.actualCod ?? d.compliance?.value),
        ),
    },
    {
      key: "contract",
      header: head(t("col_contract"), t("col_contract_sub")),
      render: (r) =>
        direction(r, false, (d) =>
          valueShower(d)(
            codFacts(d)?.contractCod ??
              d.compliance?.threshold ??
              d.consistency?.contract_value,
          ),
        ),
    },
    {
      key: "model",
      header: head(t("col_model"), t("col_model_sub")),
      render: (r) =>
        direction(r, false, (d) => valueShower(d)(d.consistency?.model_value)),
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
    ...(compare && previous
      ? [
          {
            key: "prev",
            header: t("col_prev"),
            render: (r: FindingRow) => (
              <PrevCell row={r} previous={previous.items} />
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
          {r.flags.includes("unexplained") || detailOf(r)?.data?.explanation ? (
            <Link
              className={`${styles.detail} ${styles.block}`}
              href={`/runs/${rid}/findings/${r.id}#explain`}
            >
              {t("go_explain")} →
            </Link>
          ) : null}
        </>
      ),
    },
  ];
}
