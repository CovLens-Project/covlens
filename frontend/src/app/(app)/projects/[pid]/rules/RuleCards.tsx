import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { components } from "@covlens/contracts";
import { RuleStatusBadge } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { fill, metricName, slotName } from "../../../../../lib/format";
import { ApiError, api } from "../../../../../lib/api";
import styles from "../assetTabs.module.css";
import { formatCondition, formatThreshold } from "./format";

type RuleVersionOut = components["schemas"]["RuleVersionOut"];
type RuleStatus = components["schemas"]["RuleStatus"];

const r = (key: string) => labelFor("rules", key);
// Rules a person still has to look at come first (wireframe "먼저 확인할 조건").
const OPEN: ReadonlySet<RuleStatus> = new Set(["needs_human", "pending_approval"]);

// A rule with no formula feeds no calculation: it was read from a clause type the check does not compute and is kept
// for the coverage record only (D-54). Its metric is whatever key came closest ("가용률" on every clause), so the card
// names the clause type instead, and such rules sit folded below the ones a verdict rests on.
export function isReferenceRule(rule: Pick<RuleVersionOut, "formula_id">): boolean {
  return !rule.formula_id;
}

// A reviewer's long-term approval is a separate record, not a status change (04 §2.4), so a rule
// stays `pending_approval` or `needs_human` after it is approved. Count it as done the way the
// asset badge does; other statuses already say what happened and keep their own label.
export function approvedWhileOpen(rule: Pick<RuleVersionOut, "approvals" | "status">): boolean {
  return OPEN.has(rule.status) && (rule.approvals ?? []).some((a) => !a.revoked_reason);
}

const isOpen = (rule: RuleVersionOut) => OPEN.has(rule.status) && !approvedWhileOpen(rule);

function RuleCard({ pid, rule }: { pid: string; rule: RuleVersionOut }) {
  const href = `/projects/${pid}/rules/${rule.id}`;
  return (
    <div className={styles.rcard} data-rule={rule.slot_key}>
      <div className={styles.rmain}>
        <div className={styles.rtop}>
          <span className={styles.rid}>{slotName(rule.slot_key)}</span>
        </div>
        <Link className={styles.rlabel} href={href}>
          {isReferenceRule(rule) ? slotName(rule.slot_key) : metricName(rule.metric)}
        </Link>
        <p className={styles.rval}>
          {formatCondition(rule.comparator, formatThreshold(rule.threshold))}
        </p>
        {rule.period || rule.consequence ? (
          <div className={styles.vnums}>
            {rule.period ? (
              <div>
                <small>{r("period")}</small>
                <b>{rule.period}</b>
              </div>
            ) : null}
            {rule.consequence ? (
              <div>
                <small>{r("consequence")}</small>
                <b>{rule.consequence}</b>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      <div className={styles.rside}>
        <RuleStatusBadge status={rule.status} approved={approvedWhileOpen(rule)} />
        <Link className={styles.ref} href={href}>
          {r("source")} ↗
        </Link>
      </div>
    </div>
  );
}

function Cards({ pid, rules }: { pid: string; rules: readonly RuleVersionOut[] }) {
  return (
    <div className={styles.rcards}>
      {rules.map((x) => (
        <RuleCard key={x.id} pid={pid} rule={x} />
      ))}
    </div>
  );
}

// Wireframe v3 "계약 조건 승인": status chips with counts, then open rules first and finished ones after.
export function RuleCards({ pid, status, statuses, onStatus }: { pid: string; status: RuleStatus | ""; statuses: readonly RuleStatus[]; onStatus: (s: RuleStatus | "") => void }) {
  // The status filter goes to the server (05 §2.3); the unfiltered list only feeds the chip counts.
  const all = useQuery({ queryKey: ["rules", pid, ""], queryFn: () => api.get("/v1/projects/{pid}/rules", { params: { pid } }) });
  const list = useQuery({
    queryKey: ["rules", pid, status],
    enabled: status !== "",
    queryFn: () => api.get("/v1/projects/{pid}/rules", { params: { pid }, query: { status: status === "" ? undefined : status } }),
  });
  const error = all.error ?? list.error;
  if (error) {
    return (
      <p role="alert">
        {error instanceof ApiError ? error.message : labelFor("projects", "load_error")}
      </p>
    );
  }
  if (!all.data) return <p role="status">{labelFor("projects", "loading")}</p>;
  const items = all.data.items;
  if (items.length === 0) {
    return (
      <div className={styles.emptyBox}>
        <b>{r("none_extracted")}</b>
        <p>{r("none_extracted_hint")}</p>
        <Link className={`${styles.btn} ${styles.btnPrimary}`} href={`/projects/${pid}/documents`}>
          {r("go_extract")} <span aria-hidden="true">→</span>
        </Link>
      </div>
    );
  }
  // Status chips count only rules still to be handled, so they add up to 전체 with the two counts after
  // them: approved rules keep their open status but are not waiting, and reference rules feed no
  // calculation (D-54) and sit in their own folded group.
  const waiting = (x: RuleVersionOut) => !approvedWhileOpen(x) && !isReferenceRule(x);
  const count = (s: RuleStatus) => items.filter((x) => x.status === s && waiting(x)).length;
  const approvedCount = items.filter((x) => approvedWhileOpen(x) && !isReferenceRule(x)).length;
  const referenceCount = items.filter(isReferenceRule).length;
  const filtered = list.data?.items.filter(waiting);
  const shown = statuses.filter((s) => s === status || count(s) > 0);
  const chip = (key: RuleStatus | "", label: string, n: number) => (
    <button key={key || "all"} type="button" className={`${styles.chip} ${status === key ? styles.chipOn : ""}`} aria-pressed={status === key} onClick={() => onStatus(key)}>
      {label} <span className={styles.pill}>{n}</span>
    </button>
  );
  const core = items.filter((x) => !isReferenceRule(x));
  const reference = items.filter(isReferenceRule);
  const first = core.filter(isOpen);
  const done = core.filter((x) => !isOpen(x));
  return (
    <>
      <p className={styles.infoBand}>{r("approve_help")}</p>
      <div className={styles.remain} data-testid="rules-remaining">
        <b>{first.length}</b>
        <span>{r("remaining")}</span>
        <div className={styles.remainBar} aria-hidden="true">
          <i style={{ flex: done.length }} />
          <i className={styles.remainOpen} style={{ flex: first.length }} />
        </div>
        <small>{fill(r("confirmed_of"), { done: done.length, total: core.length })}</small>
      </div>
      <div className={`${styles.row} ${styles.filterBox}`} role="group" aria-label={r("status_filter")}>
        <span className={styles.rlabel}>{r("status_filter")}</span>
        {chip("", r("status_all"), items.length)}
        {shown.map((s) => chip(s, labelFor("rule_status", s), count(s)))}
        {approvedCount > 0 ? (
          <span className={styles.chip} data-chip="approved">
            {labelFor("approval_scope", "long_term")} <span className={styles.pill}>{approvedCount}</span>
          </span>
        ) : null}
        {referenceCount > 0 ? (
          <span className={styles.chip} data-chip="reference">
            {r("chip_reference")} <span className={styles.pill}>{referenceCount}</span>
          </span>
        ) : null}
      </div>
      {status === "" ? (
        <>
          <div className={styles.rgroup}>
            <h3>
              {r("group_first")} <span className={styles.pill}>{first.length}</span>
            </h3>
            {first.length > 0 ? <Cards pid={pid} rules={first} /> : null}
          </div>
          {done.length > 0 ? (
            <div className={styles.rgroup}>
              <h3>
                {r("group_done")} <span className={styles.pill}>{done.length}</span>
              </h3>
              <Cards pid={pid} rules={done} />
            </div>
          ) : null}
          {reference.length > 0 ? (
            <details className={styles.rgroup} data-group="reference">
              <summary>
                <b>{fill(r("group_reference"), { count: reference.length })}</b> <small className={styles.muted}>{r("group_reference_sub")}</small>
              </summary>
              <Cards pid={pid} rules={reference} />
            </details>
          ) : null}
        </>
      ) : filtered && filtered.length > 0 ? (
        <div className={styles.rgroup}>
          <Cards pid={pid} rules={filtered} />
        </div>
      ) : filtered ? (
        <div className={styles.empty}>
          <b>{r("filtered_empty")}</b>
          <p>{r("filtered_empty_hint")}</p>
        </div>
      ) : (
        <p role="status">{labelFor("projects", "loading")}</p>
      )}
    </>
  );
}
