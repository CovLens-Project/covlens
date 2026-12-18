"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { LABELS_KO, type components } from "@covlens/contracts";
import { Button, Dialog, RuleStatusBadge } from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../../lib/api";
import { fill, formatDateTime, keyName, metricName, nameOr, slotName } from "../../../../../../lib/format";
import styles from "../../../projects.module.css";
import { ClauseText, ColumnHeads, ViewSwitch, parseView } from "../../ClauseTextView";
import { ProjectFrame } from "../../ProjectHeader";
import { NotRedistributable, PageImageBox } from "../../documents/[did]/PageImageDialog";
import { authorLabel, comparatorName, formatThreshold } from "../format";
import { approvedWhileOpen } from "../RuleCards";

type RuleVersionDetail = components["schemas"]["RuleVersionDetail"];
type Evidence = RuleVersionDetail["evidence"] extends (infer E)[] | undefined ? E : never;
type ClauseEvidence = components["schemas"]["ClauseEvidence"];

const r = (key: string) => labelFor("rules", key);
const c = (key: string) => labelFor("clause_view", key);

function ClauseEvidenceItem({ ev, view }: { ev: ClauseEvidence; view: ReturnType<typeof parseView> }) {
  const [open, setOpen] = useState(false);
  const page = ev.page;
  return (
    <article className={styles.clause} data-evidence-kind="clause" data-clause={ev.clause_no}>
      <div className={styles.clauseHead}>
        <span>{fill(r("evidence_clause"), { doc: ev.document_title, version: ev.version_label, clause: ev.clause_no })}</span>
        {page !== null && page !== undefined ? <span>· {fill(c("page"), { page })}</span> : null}
        {ev.page_image_url ? (
          <Button size="sm" onClick={() => setOpen(true)}>
            {page !== null && page !== undefined ? fill(c("view_page"), { page }) : r("view_page_image")}
          </Button>
        ) : null}
      </div>
      <ClauseText view={view} excerpt={ev.excerpt} translation={{ status: ev.translation_status, text_ko: ev.translation_ko }} />
      {ev.page_image_url ? null : <NotRedistributable sourceUrl={ev.source_url} />}
      {open && ev.page_image_url ? (
        <Dialog open title={c("page_image_title")} cancelLabel={c("close")} onCancel={() => setOpen(false)} size="wide">
          <PageImageBox
            url={ev.page_image_url}
            alt={fill(c("page_image_alt"), { page: page ?? 0 })}
            bboxes={ev.bbox ? [ev.bbox] : []}
          />
        </Dialog>
      ) : null}
    </article>
  );
}

function SummaryEvidence({ ev }: { ev: Exclude<Evidence, ClauseEvidence> }) {
  let text: string;
  switch (ev.kind) {
    case "document":
      text = fill(r("evidence_document"), { doc: ev.document_title, role: labelFor("document_role", ev.role) });
      break;
    case "model_cell":
      text = fill(r("evidence_model_cell"), { sheet: ev.sheet, cell: ev.cell, value: ev.value ?? r("value_missing") });
      break;
    case "actual_row":
      text = fill(r("evidence_actual_row"), { doc: ev.document_title, row: ev.row });
      break;
    case "calc":
      text = fill(r("evidence_calc"), { formula: nameOr(LABELS_KO.formula_name, ev.formula_id), result: ev.result });
      break;
  }
  return (
    <p className={styles.row} data-evidence-kind={ev.kind}>
      {text}
    </p>
  );
}

function EvidencePanel({ evidence }: { evidence: readonly Evidence[] }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const view = parseView(search.get("view"));
  const hasClause = evidence.some((e) => e.kind === "clause");

  function setView(v: string) {
    const next = new URLSearchParams(search.toString());
    next.set("view", v);
    router.replace(`${pathname}?${next.toString()}`);
  }

  return (
    <section className={styles.inner} aria-label={r("evidence_title")}>
      <h3>{r("evidence_title")}</h3>
      {evidence.length === 0 ? <p className={styles.muted}>{r("no_evidence")}</p> : null}
      {hasClause ? (
        <div className={styles.row}>
          <ViewSwitch view={view} onChange={setView} />
        </div>
      ) : null}
      {hasClause && view === "both" ? <ColumnHeads /> : null}
      {evidence.map((e) =>
        e.kind === "clause" ? <ClauseEvidenceItem key={e.evidence_id} ev={e} view={view} /> : <SummaryEvidence key={e.evidence_id} ev={e} />,
      )}
    </section>
  );
}

function Condition({ rule }: { rule: RuleVersionDetail }) {
  const rows: [string, string][] = [
    [r("metric"), metricName(rule.metric)],
    [r("comparator"), comparatorName(rule.comparator)],
    [r("threshold"), formatThreshold(rule.threshold)],
    [r("period"), rule.period ?? "-"],
    [r("consequence"), rule.consequence ?? "-"],
    [r("formula"), rule.formula_id ? ((LABELS_KO.formula_name as Record<string, string>)[rule.formula_id] ?? keyName(rule.formula_id)) : r("no_formula")],
  ];
  const deductions = rule.deductions ?? [];
  return (
    <section className={styles.inner} aria-label={r("condition_title")}>
      <h3>{r("condition_title")}</h3>
      <dl className={styles.condRows}>
        {rows.map(([k, v]) => (
          <div key={k} className={styles.condRow}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
        <div className={styles.condRow}>
          <dt>{r("deductions")}</dt>
          <dd>{deductions.length === 0 ? r("no_deductions") : deductions.map((d) => JSON.stringify(d)).join(", ")}</dd>
        </div>
      </dl>
      <h3>{r("quote_title")}</h3>
      {rule.quote ? <blockquote className={styles.clauseText}>{rule.quote}</blockquote> : <p className={styles.muted}>{r("no_quote")}</p>}
    </section>
  );
}

function Approvals({ rule }: { rule: RuleVersionDetail }) {
  const approvals = rule.approvals ?? [];
  return (
    <section className={styles.inner} aria-label={r("approvals_title")}>
      <h3>{r("approvals_title")}</h3>
      {approvals.length === 0 ? <p className={styles.muted}>{r("no_approvals")}</p> : null}
      <ul>
        {approvals.map((a) => (
          <li key={`${a.approved_by}-${a.approved_at}`}>
            {r("approved_by")} {a.approved_by.slice(0, 8)} · {r("approved_at")} {formatDateTime(a.approved_at)} · {labelFor("approval_scope", "long_term")}
            {a.run_id ? ` · ${fill(r("approval_run"), { run: a.run_id.slice(0, 8) })}` : ""}
            {a.revoked_reason ? ` · ${r("revoked_reason")}: ${a.revoked_reason}` : ""}
          </li>
        ))}
      </ul>
    </section>
  );
}

function StatusNote({ status }: { status: RuleVersionDetail["status"] }) {
  const key = { reused: "reused_note", pending_approval: "pending_note", needs_human: "needs_human_note", run_approved: "run_approved_note", human_revised: null, rejected: null }[status];
  return key ? <p role="note">{r(key)}</p> : null;
}

export function RuleDetailScreen({ pid, rvid }: { pid: string; rvid: string }) {
  const query = useQuery({ queryKey: ["rule-version", rvid], queryFn: () => api.get("/v1/rule-versions/{rvid}", { params: { rvid } }) });
  const rule = query.data;
  const interpretations = rule?.interpretations ?? [];
  return (
    <ProjectFrame pid={pid} active="rules">
      <div className={`${styles.row} ${styles.subtabs}`} role="group" aria-label={r("subtabs_label")}>
        {(["rules", "mappings", "alert_policy"] as const).map((k) => (
          <Link key={k} className={`${styles.pill} ${k === "rules" ? styles.pillActive : ""}`} href={k === "rules" ? `/projects/${pid}/rules` : `/projects/${pid}/rules?tab=${k}`}>
            {r(`subtab_${k}`)}
          </Link>
        ))}
      </div>
      {query.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {query.isError ? (
        <p role="alert" className={styles.error}>
          {query.error instanceof ApiError ? query.error.message : labelFor("projects", "load_error")}
        </p>
      ) : null}
      {rule ? (
        <>
          <section className={styles.panel}>
            <h2 className={styles.row}>
              {r("detail_title")} · {slotName(rule.slot_key)}
              <RuleStatusBadge status={rule.status} approved={approvedWhileOpen(rule)} />
            </h2>
            <p className={styles.muted}>
              {r("col_author")} {authorLabel(rule.author)}
            </p>
            {approvedWhileOpen(rule) ? null : <StatusNote status={rule.status} />}
            <p>
              {r("supersedes")}:{" "}
              {rule.supersedes_id ? (
                <Link className={styles.link} href={`/projects/${pid}/rules/${rule.supersedes_id}`}>
                  {rule.supersedes_id.slice(0, 8)}
                </Link>
              ) : (
                <span className={styles.muted}>{r("no_supersedes")}</span>
              )}
            </p>
            <p className={styles.muted}>{r("approve_elsewhere")}</p>
          <div className={styles.cols}>
            <div>
              <Condition rule={rule} />
              {rule.status === "needs_human" ? (
                <section className={styles.inner} aria-label={r("interpretations_title")}>
                  <h3>{r("interpretations_title")}</h3>
                  <p className={styles.muted}>{r("interpretations_note")}</p>
                  <ul>
                    {interpretations.map((i) => (
                      <li key={i.label}>
                        <strong>{i.label}</strong> {i.description}
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}
              <Approvals rule={rule} />
            </div>
            <EvidencePanel evidence={rule.evidence ?? []} />
          </div>
          <div className={styles.detailFoot}>
            <Link className={`${styles.cta} ${styles.backLink}`} href={`/projects/${pid}/rules`}>
              {r("back")}
            </Link>
          </div>
          </section>
        </>
      ) : null}
    </ProjectFrame>
  );
}
