"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { LABELS_KO, type components } from "@covlens/contracts";
import {
  Badge,
  FlagBadges,
  Icon,
} from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../../lib/api";
import {
  fill,
  calcInputUnit,
  formatNumber,
  inputUnit,
  PRIMARY_OUTPUT,
  withNameUnit,
  nameOr,
} from "../../../../../../lib/format";
import { readableCodes } from "../../../../../../lib/codeWords";
import { rowTitle } from "../../../../../../lib/rowTitle";
import {
  ClauseText,
  ColumnHeads,
  ViewSwitch,
  type View,
} from "../../../../projects/[pid]/ClauseTextView";
import {
  NotRedistributable,
  PageImageBox,
} from "../../../../projects/[pid]/documents/[did]/PageImageDialog";
import { RunFrame } from "../../../RunFrame";
import runStyles from "../../../runs.module.css";
import styles from "../findings.module.css";
import {
  consistencyLabel,
  describeEvidence,
  flagsOf,
  codFacts,
  marginHours,
  delayText,
  otherCalcs,
  show,
  showQuantity,
  t,
  valueShower,
  factorRows,
  ratioAsPercent,
  type CodFacts,
} from "../format";

type FindingDetail = components["schemas"]["FindingDetail"];
type Evidence = FindingDetail["evidence"][number];
type CalcRecord = components["schemas"]["CalcRecord"];

const CALC_VALUES: Record<string, string> = LABELS_KO.calc_value;

function CalcRecordView({
  calc,
  evidence,
}: {
  calc: CalcRecord;
  evidence: readonly Evidence[];
}) {
  const source = (id: string | null | undefined) => {
    if (!id) return t("no_value");
    const e = evidence.find((x) => x.evidence_id === id);
    return e ? describeEvidence(e) : id;
  };
  const outputs = Object.entries(calc.outputs ?? {});
  const hasText = outputs.some(([, v]) => typeof v === "string");
  // The calc record stores no unit and no evidence per input (compare.calc_row): the unit comes from
  // the formula's input dictionary or the input's name, and the source column shows only when some input carries evidence.
  const unitOf = (i: CalcRecord["inputs"][number]) => calcInputUnit(i.name, i.unit) || inputUnit(i.name);
  const hasUnit = calc.inputs.some((i) => unitOf(i) !== "");
  const hasSource = calc.inputs.some((i) => i.evidence_id);
  return (
    <div data-calc={calc.formula_id}>
      <p>
        {t("formula")}:{" "}
        <strong>{nameOr(LABELS_KO.formula_name, calc.formula_id)}</strong>
        {calc.formula_version
          ? ` · ${t("formula_version")} ${calc.formula_version}`
          : ""}
      </p>
      {calc.inputs.length > 0 ? (
      <table className={styles.calc} aria-label={t("calc_inputs")}>
        <thead>
          <tr>
            <th>{t("input_name")}</th>
            <th>{t("input_value")}</th>
            {hasUnit ? <th>{t("input_unit")}</th> : null}
            {hasSource ? <th>{t("input_source")}</th> : null}
          </tr>
        </thead>
        <tbody>
          {calc.inputs.map((i) => (
            <tr key={`${i.name}-${i.evidence_id ?? ""}`}>
              <td>{nameOr(CALC_VALUES, i.name)}</td>
              <td>{show(i.value)}</td>
              {hasUnit ? <td>{unitOf(i) || show(null)}</td> : null}
              {hasSource ? <td>{source(i.evidence_id)}</td> : null}
            </tr>
          ))}
        </tbody>
      </table>
      ) : null}
      {outputs.length > 0 ? (
        <ul className={runStyles.list} aria-label={t("calc_output")}>
          {outputs.map(([name, value]) => (
            <li key={name}>
              {nameOr(CALC_VALUES, name)}:{" "}
              <strong>
                {typeof value === "boolean"
                  ? value
                    ? t("yes")
                    : t("no")
                  : typeof value === "number"
                    ? name === "delay_days"
                      ? (delayText(value) ?? formatNumber(value))
                      : withNameUnit(formatNumber(value), name)
                    : (value ?? t("no_value"))}
              </strong>
            </li>
          ))}
        </ul>
      ) : null}
      {/* A date formula's number is only a stand-in for the contract (flags as 1/0); its outputs above are the result. */}
      {hasText ? null : (
        <p>
          {t("calc_result")}: <strong>{calc.formula_id === "at.cod_delay_days" ? (delayText(calc.result) ?? show(calc.result)) : withNameUnit(show(calc.result), PRIMARY_OUTPUT[calc.formula_id] ?? "")}</strong>
        </p>
      )}
    </div>
  );
}

function EvidenceItem({ e, view }: { e: Evidence; view: View }) {
  const head = (
    <p>
      <strong>{labelFor("evidence_kind", e.kind)}</strong> ·{" "}
      {describeEvidence(e)}
      {e.kind === "model_cell" ? ` · ${show(e.value)}` : ""}
      {e.kind === "model_cell" && e.model_version
        ? ` · ${fill(t("model_version"), { version: e.model_version })}`
        : ""}
      {e.kind === "calc" ? ` · ${show(e.result)}` : ""}
    </p>
  );
  if (e.kind !== "clause")
    return (
      <li className={styles.evidence} data-evidence-kind={e.kind}>
        {head}
      </li>
    );
  return (
    <li className={styles.evidence} data-evidence-kind="clause">
      {head}
      {(e.cross_references ?? []).map((x) => (
        <p key={`${x.written}|${x.suggested}`} className={runStyles.muted}>
          {fill(t("xref_note"), { written: x.written, suggested: x.suggested })}
        </p>
      ))}
      <ClauseText
        view={view}
        excerpt={e.excerpt}
        translation={{
          status: e.translation_status,
          text_ko: e.translation_ko,
        }}
      />
      {e.page_image_url ? (
        <>
          <p className={runStyles.muted}>
            {t("page_image")} ·{" "}
            {e.page !== null && e.page !== undefined
              ? fill(t("clause_page"), { page: e.page })
              : ""}
          </p>
          <PageImageBox
            url={e.page_image_url}
            alt={fill(t("page_image_alt"), {
              doc: e.document_title,
              page: e.page ?? 0,
            })}
            bboxes={e.bbox ? [e.bbox] : []}
          />
        </>
      ) : (
        // No signed URL means the document is not redistributable (05 §1): excerpt and source link only.
        <NotRedistributable sourceUrl={e.source_url} />
      )}
    </li>
  );
}

function FactorTable({ factors }: { factors: NonNullable<FindingDetail["explanation"]>["factors"] }) {
  const rows = factorRows(factors);
  if (rows.length === 0) return null;
  return (
    <table className={styles.calc} aria-label={t("factors_title")}>
      <thead>
        <tr>
          <th>{t("factor_col_name")}</th>
          <th>{t("factor_col_value")}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key} data-factor={r.kind}>
            <td>{r.name}</td>
            <td>{showQuantity({ value: r.value, unit: r.unit })}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function CodPanel({ cod }: { cod: CodFacts }) {
  const row = (key: string, label: string, value: string | undefined) => (
    <div key={key} data-cod={key}>
      <dt>{label}</dt>
      <dd>{value ?? t("no_value")}</dd>
    </div>
  );
  const yesNo = (v: boolean | undefined, yes: string, no: string) =>
    v === undefined ? undefined : v ? yes : no;
  return (
    <dl className={styles.codDates} aria-label={t("cod_title")}>
      {row("contract_cod", t("cod_contract"), cod.contractCod)}
      {row("actual_cod", t("cod_actual"), cod.actualCod)}
      {row("delay_days", t("cod_delay"), delayText(cod.delayDays))}
      {row(
        "termination_from",
        t("cod_termination"),
        cod.terminationFrom === undefined
          ? undefined
          : `${cod.terminationFrom} (${yesNo(cod.terminationReached, t("cod_reached"), t("cod_not_reached")) ?? t("no_value")})`,
      )}
      {row(
        "change_limit",
        t("cod_change_limit"),
        cod.changeLimit === undefined
          ? undefined
          : `${cod.changeLimit} (${yesNo(cod.withinLimit, t("cod_within"), t("cod_beyond")) ?? t("no_value")})`,
      )}
    </dl>
  );
}

function Directions({ f }: { f: FindingDetail }) {
  const c = f.consistency;
  const p = f.compliance;
  const hours = marginHours(f);
  // A date item (COD): the dates and the delay come from the calc record; the generic value/threshold are not dates.
  const cod = codFacts(f);
  const cell = f.evidence.find((e) => e.kind === "model_cell");
  const val = valueShower(f);
  return (
    <div className={styles.cards}>
      <section className={styles.card} aria-label={t("compare_title")}>
        <span className={styles.cardIcon} aria-hidden="true">
          <Icon name="alert" size={20} />
        </span>
        <h3>{t("compare_title")}</h3>
        <p className={styles.big}>{cod ? show(cod.actualCod) : val(p?.value)}</p>
        <p>
          {cod ? t("cod_delay") : t("margin")}: {cod ? show(delayText(cod.delayDays)) : showQuantity(p?.margin)} {hours}
        </p>
      </section>
      <section className={styles.card} aria-label={t("basis_title")}>
        <span className={styles.cardIcon} aria-hidden="true">
          <Icon name="check" size={20} />
        </span>
        <h3>{t("basis_title")}</h3>
        <p className={styles.big}>{cod ? show(cod.contractCod) : val(p?.threshold)}</p>
        <p>{t("basis_note")}</p>
      </section>
      <section className={styles.card} aria-label={t("assumption_title")}>
        <span className={styles.cardIcon} aria-hidden="true">
          <Icon name="layers" size={20} />
        </span>
        <h3>{t("assumption_title")}</h3>
        <p className={styles.big}>
          {val(c?.model_value)}
          {/* The cell names where the model value came from; with no value ("-") it would read as "-Assumptions!C8". */}
          {cell && cell.kind === "model_cell" && c?.model_value != null ? <span className={styles.cellChip}>{`${cell.sheet}!${cell.cell}`}</span> : null}
        </p>
        <p>{t("assumption_note")}</p>
      </section>
    </div>
  );
}

// "어떻게 나온 판정인가": the consistency and deviation results the three cards do not carry.
function HowSection({ f }: { f: FindingDetail }) {
  const c = f.consistency;
  const d = f.deviation;
  const val = valueShower(f);
  if (!c && !d) return null;
  return (
    <section className={styles.sec} aria-label={t("how_title")}>
      <h2>{t("how_title")}</h2>
      <dl className={styles.how}>
        {c ? (
          <>
            <dt>{t("consistency_title")}</dt>
            <dd>
              {consistencyLabel(c.result)} · {t("contract_value")}: {val(c.contract_value)} · {t("model_value")}: {val(c.model_value)}
            </dd>
          </>
        ) : null}
        {d ? (
          <>
            <dt>{t("deviation_title")}</dt>
            <dd>
              {showQuantity(d)} · {d.material ? t("material") : t("not_material")}
            </dd>
          </>
        ) : null}
      </dl>
    </section>
  );
}

function Body({ rid, f }: { rid: string; f: FindingDetail }) {
  const [view, setView] = useState<View>("both");
  const hasClause = f.evidence.some((e) => e.kind === "clause");
  const calcs: { key: string; calc: CalcRecord }[] = f.compliance?.calc
    ? [{ key: "compliance", calc: f.compliance.calc }]
    : [];
  const others = otherCalcs(f);
  const cod = codFacts(f);
  const ex = f.explanation;
  return (
    <>
      <div className={styles.backRow}>
        <Link className={runStyles.ghost} href={`/runs/${rid}/findings`}>
          {t("back")}
        </Link>
        <Link className={runStyles.primary} href={`/runs/${rid}/review`}>
          {t("go_checklist")}
        </Link>
      </div>
      <div className={runStyles.panel}>
        <section aria-label={t("lead_in_detail")}>
          <div className={runStyles.row}>
            <Badge verdict={f.verdict} />
            <FlagBadges flags={flagsOf(f)} />
            {f.overridden_by_review ? (
              <span className={runStyles.muted}>{t("overridden")}</span>
            ) : null}
          </div>
          <h1 className={runStyles.title}>{rowTitle(f.item_key, f.title)}</h1>
          {f.next_test_date ? (
            <p className={runStyles.muted}>
              {t("next_test_date")} {f.next_test_date}
            </p>
          ) : null}
          {f.verdict === "undeterminable" ? (
            <div
              className={styles.reason}
              role="note"
              aria-label={t("reason_title")}
            >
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
              {t("reasons_title")}:{" "}
              {f.reason_codes
                .map((code) => labelFor("reason_code", code))
                .join(" · ")}
            </p>
          ) : null}
          <Directions f={f} />
        </section>

        <HowSection f={f} />
        <section className={styles.sec} aria-label={t("calc_title")}>
          <h2>{t("calc_title")}</h2>
          {cod ? <CodPanel cod={cod} /> : null}
          {calcs.length === 0 && others.length === 0 ? (
            <p className={runStyles.muted}>{t("calc_none")}</p>
          ) : (
            calcs.map((c) => (
              <CalcRecordView key={c.key} calc={c.calc} evidence={f.evidence} />
            ))
          )}
          {others.length > 0 ? (
            <>
              <h3>{t("calc_other")}</h3>
              {others.map((c) => (
                <CalcRecordView
                  key={c.formula_id}
                  calc={c}
                  evidence={f.evidence}
                />
              ))}
            </>
          ) : null}
        </section>

        <section className={styles.sec} aria-label={t("evidence_title")}>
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

        <section id="explain" className={styles.sec} aria-label={t("explain_title")}>
          <h2>
            {t("explain_title")}{" "}
            {ex?.unexplained ? <Badge flag="unexplained" /> : null}
          </h2>
          {!ex ? (
            <p className={runStyles.muted}>{t("explain_none")}</p>
          ) : (
            <>
              {ex.residual_ratio !== null && ex.residual_ratio !== undefined ? (
                <p>
                  {t("residual")} {ratioAsPercent(ex.residual_ratio)}
                </p>
              ) : null}
              <FactorTable factors={ex.factors} />
              <h3>{t("hypotheses_title")}</h3>
              <ul className={styles.evidenceList}>
                {ex.hypotheses?.map((h) => (
                  <li
                    key={h.text}
                    className={styles.evidence}
                    data-outcome={h.outcome}
                  >
                    <strong>{labelFor("hypothesis_outcome", h.outcome)}</strong>{" "}
                    · {readableCodes(h.text)}
                    {h.evidence && h.evidence.length > 0 ? (
                      <span className={styles.sub}>
                        {h.evidence.map(describeEvidence).join(" · ")}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
              {ex.questions && ex.questions.length > 0 ? (
                <>
                  <h3>{t("questions_title")}</h3>
                  <ol>
                    {ex.questions.map((q) => (
                      <li key={q}>{readableCodes(q)}</li>
                    ))}
                  </ol>
                </>
              ) : null}
            </>
          )}
        </section>

        {f.interpretation_results && f.interpretation_results.length > 0 ? (
          <section className={styles.sec} aria-label={t("interp_title")}>
            <h2>{t("interp_title")}</h2>
            <p className={runStyles.muted}>{t("interp_note")}</p>
            <div className={styles.interp}>
              {f.interpretation_results.map((r) => (
                <div
                  key={r.label}
                  className={styles.card}
                  data-interpretation={r.label}
                >
                  <h3>{r.label}</h3>
                  <p>{r.description}</p>
                  <Badge verdict={r.verdict} />
                  {r.calc ? (
                    <CalcRecordView calc={r.calc} evidence={f.evidence} />
                  ) : null}
                </div>
              ))}
            </div>
          </section>
        ) : null}
      </div>
    </>
  );
}

export function FindingDetailScreen({
  rid,
  fid,
}: {
  rid: string;
  fid: string;
}) {
  const q = useQuery({
    queryKey: ["finding", fid],
    queryFn: () => api.get("/v1/findings/{fid}", { params: { fid } }),
  });
  const run = useQuery({
    queryKey: ["run", rid],
    queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }),
  });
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
