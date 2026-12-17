"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import type { components } from "@covlens/contracts";
import { Badge, FlagBadges } from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../../lib/api";
import { fill } from "../../../../../../lib/format";
import { rowTitle } from "../../../../../../lib/rowTitle";
import { ClauseText, ColumnHeads, ViewSwitch, type View } from "../../../../projects/[pid]/ClauseTextView";
import { NotRedistributable, PageImageBox } from "../../../../projects/[pid]/documents/[did]/PageImageDialog";
import { RunFrame } from "../../../RunFrame";
import runStyles from "../../../runs.module.css";
import styles from "../findings.module.css";
import { consistencyLabel, describeEvidence, flagsOf, show, showQuantity, t } from "../format";

type FindingDetail = components["schemas"]["FindingDetail"];
type Evidence = FindingDetail["evidence"][number];
type CalcRecord = components["schemas"]["CalcRecord"];

function CalcRecordView({ calc, evidence }: { calc: CalcRecord; evidence: readonly Evidence[] }) {
  const source = (id: string | null | undefined) => {
    if (!id) return t("no_value");
    const e = evidence.find((x) => x.evidence_id === id);
    return e ? describeEvidence(e) : id;
  };
  return (
    <div data-calc={calc.formula_id}>
      <p>
        {t("formula")}: <code>{calc.formula_id}</code>
        {calc.formula_version ? ` · ${t("formula_version")} ${calc.formula_version}` : ""}
      </p>
      <table className={styles.calc} aria-label={t("calc_inputs")}>
        <thead>
          <tr>
            <th>{t("input_name")}</th>
            <th>{t("input_value")}</th>
            <th>{t("input_unit")}</th>
            <th>{t("input_source")}</th>
          </tr>
        </thead>
        <tbody>
          {calc.inputs.map((i) => (
            <tr key={`${i.name}-${i.evidence_id ?? ""}`}>
              <td>{i.name}</td>
              <td>{show(i.value)}</td>
              <td>{show(i.unit)}</td>
              <td>{source(i.evidence_id)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        {t("calc_result")}: <strong>{show(calc.result)}</strong>
      </p>
    </div>
  );
}

function EvidenceItem({ e, view }: { e: Evidence; view: View }) {
  const head = (
    <p>
      <strong>{labelFor("evidence_kind", e.kind)}</strong> · {describeEvidence(e)}
      {e.kind === "model_cell" ? ` · ${show(e.value)}` : ""}
      {e.kind === "model_cell" && e.model_version ? ` · ${fill(t("model_version"), { version: e.model_version })}` : ""}
      {e.kind === "calc" ? ` · ${show(e.result)}` : ""}
     
    </p>
  );
  if (e.kind !== "clause") return <li className={styles.evidence} data-evidence-kind={e.kind}>{head}</li>;
  return (
    <li className={styles.evidence} data-evidence-kind="clause">
      {head}
      {(e.cross_references ?? []).map((x) => (
        <p key={`${x.written}|${x.suggested}`} className={runStyles.muted}>{fill(t("xref_note"), { written: x.written, suggested: x.suggested })}</p>
      ))}
      <ClauseText view={view} excerpt={e.excerpt} translation={{ status: e.translation_status, text_ko: e.translation_ko }} />
      {e.page_image_url ? (
        <>
          <p className={runStyles.muted}>
            {t("page_image")} · {e.page !== null && e.page !== undefined ? fill(t("clause_page"), { page: e.page }) : ""}
          </p>
          <PageImageBox url={e.page_image_url} alt={fill(t("page_image_alt"), { doc: e.document_title, page: e.page ?? 0 })} bboxes={e.bbox ? [e.bbox] : []} />
        </>
      ) : (
        // No signed URL means the document is not redistributable (05 §1): excerpt and source link only.
        <NotRedistributable sourceUrl={e.source_url} />
      )}
    </li>
  );
}

function Directions({ f }: { f: FindingDetail }) {
  const c = f.consistency;
  const p = f.compliance;
  const d = f.deviation;
  return (
    <div className={styles.cards}>
      <section className={styles.card} aria-label={t("consistency_title")}>
        <h3>{t("consistency_title")}</h3>
        <p className={styles.big}>{c ? consistencyLabel(c.result) : t("no_value")}</p>
        <p>{t("contract_value")}: {show(c?.contract_value)}</p>
        <p>{t("model_value")}: {show(c?.model_value)}</p>
      </section>
      <section className={styles.card} aria-label={t("compliance_title")}>
        <h3>{t("compliance_title")}</h3>
        <p className={styles.big}>{show(p?.value)}</p>
        <p>{t("threshold")}: {show(p?.threshold)}</p>
        <p>{t("margin")}: {showQuantity(p?.margin)}</p>
      </section>
      <section className={styles.card} aria-label={t("deviation_title")}>
        <h3>{t("deviation_title")}</h3>
        <p className={styles.big}>{d ? showQuantity(d) : t("no_value")}</p>
        <p>{d ? (d.material ? t("material") : t("not_material")) : t("no_value")}</p>
      </section>
    </div>
  );
}

function Body({ rid, f }: { rid: string; f: FindingDetail }) {
  const [view, setView] = useState<View>("both");
  const hasClause = f.evidence.some((e) => e.kind === "clause");
  const calcs: { key: string; calc: CalcRecord }[] = f.compliance?.calc ? [{ key: "compliance", calc: f.compliance.calc }] : [];
  const ex = f.explanation;
  return (
    <>
      <div className={styles.backRow}>
        <Link className={runStyles.ghost} href={`/runs/${rid}/findings`}>
          {t("back")}
        </Link>
      </div>
      <section className={runStyles.panel} aria-label={t("lead_in_detail")}>
        <div className={runStyles.row}>
          <Badge verdict={f.verdict} />
          <FlagBadges flags={flagsOf(f)} />
          {f.overridden_by_review ? <span className={runStyles.muted}>{t("overridden")}</span> : null}
        </div>
        <h1 className={runStyles.title}>
          {rowTitle(f.item_key, f.title)} <span className={styles.sub}>{f.item_key}</span>
        </h1>
        {f.next_test_date ? <p className={runStyles.muted}>{t("next_test_date")} {f.next_test_date}</p> : null}
        {f.verdict === "undeterminable" ? (
          <div className={styles.reason} role="note" aria-label={t("reason_title")}>
            <h2>{t("reason_title")}</h2>
            {f.reason_codes.length === 0 ? (
              <p>{t("no_value")}</p>
            ) : (
              <ul className={runStyles.list}>
                {f.reason_codes.map((code) => (
                  <li key={code}>{labelFor("reason_code", code)}</li>
                ))}
              </ul>
            )}
          </div>
        ) : f.reason_codes.length > 0 ? (
          <p>
            {t("reasons_title")}: {f.reason_codes.map((code) => labelFor("reason_code", code)).join(" · ")}
          </p>
        ) : null}
        <Directions f={f} />
      </section>

      <section className={runStyles.panel} aria-label={t("calc_title")}>
        <h2>{t("calc_title")}</h2>
        {calcs.length === 0 ? <p className={runStyles.muted}>{t("calc_none")}</p> : calcs.map((c) => <CalcRecordView key={c.key} calc={c.calc} evidence={f.evidence} />)}
      </section>

      <section className={runStyles.panel} aria-label={t("evidence_title")}>
        <h2>{t("evidence_title")}</h2>
        {hasClause ? (
          <>
            <ViewSwitch view={view} onChange={setView} />
            {view === "both" ? <ColumnHeads /> : null}
          </>
        ) : null}
        {f.evidence.length === 0 ? (
          <p className={runStyles.muted}>{t("evidence_none")}</p>
        ) : (
          <ul className={styles.evidenceList}>
            {f.evidence.map((e) => (
              <EvidenceItem key={e.evidence_id} e={e} view={view} />
            ))}
          </ul>
        )}
      </section>

      <section className={runStyles.panel} aria-label={t("explain_title")}>
        <h2>
          {t("explain_title")} {ex?.unexplained ? <Badge flag="unexplained" /> : null}
        </h2>
        {!ex ? (
          <p className={runStyles.muted}>{t("explain_none")}</p>
        ) : (
          <>
            {ex.residual_ratio !== null && ex.residual_ratio !== undefined ? (
              <p>
                {t("residual")}: {show(ex.residual_ratio)}
              </p>
            ) : null}
            <h3>{t("hypotheses_title")}</h3>
            <ul className={styles.evidenceList}>
              {ex.hypotheses?.map((h) => (
                <li key={h.text} className={styles.evidence} data-outcome={h.outcome}>
                  <strong>{labelFor("hypothesis_outcome", h.outcome)}</strong> · {h.text}
                  {h.evidence && h.evidence.length > 0 ? <span className={styles.sub}>{h.evidence.map(describeEvidence).join(" · ")}</span> : null}
                </li>
              ))}
            </ul>
            {ex.questions && ex.questions.length > 0 ? (
              <>
                <h3>{t("questions_title")}</h3>
                <ol>
                  {ex.questions.map((q) => (
                    <li key={q}>{q}</li>
                  ))}
                </ol>
              </>
            ) : null}
          </>
        )}
      </section>

      {f.interpretation_results && f.interpretation_results.length > 0 ? (
        <section className={runStyles.panel} aria-label={t("interp_title")}>
          <h2>{t("interp_title")}</h2>
          <p className={runStyles.muted}>{t("interp_note")}</p>
          <div className={styles.interp}>
            {f.interpretation_results.map((r) => (
              <div key={r.label} className={styles.card} data-interpretation={r.label}>
                <h3>{r.label}</h3>
                <p>{r.description}</p>
                <Badge verdict={r.verdict} />
                {r.calc ? <CalcRecordView calc={r.calc} evidence={f.evidence} /> : null}
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </>
  );
}

export function FindingDetailScreen({ rid, fid }: { rid: string; fid: string }) {
  const q = useQuery({ queryKey: ["finding", fid], queryFn: () => api.get("/v1/findings/{fid}", { params: { fid } }) });
  const run = useQuery({ queryKey: ["run", rid], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }) });
  const content = (
    <>
      {q.isPending ? <p role="status">{t("detail_loading")}</p> : null}
      {q.isError ? (
        <p role="alert" className={runStyles.error}>
          {q.error instanceof ApiError ? q.error.message : t("load_error")}
        </p>
      ) : null}
      {q.data ? <Body rid={rid} f={q.data} /> : null}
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
