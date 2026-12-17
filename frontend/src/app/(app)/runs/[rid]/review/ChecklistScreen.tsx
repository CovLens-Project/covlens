"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { LABELS_KO, type Verdict, type components } from "@covlens/contracts";
import { Badge, Button, FlagBadges } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { errorText } from "../../../../../lib/errors";
import { useSession } from "../../../../../lib/auth";
import { calcInputUnit, fill, nameOr } from "../../../../../lib/format";
import { readableCodes } from "../../../../../lib/codeWords";
import { rowTitle } from "../../../../../lib/rowTitle";
import { hasRole } from "../../../../../lib/roles";
import { ClauseText, ColumnHeads } from "../../../projects/[pid]/ClauseTextView";
import { RunFrame, StepNext } from "../../RunFrame";
import runStyles from "../../runs.module.css";
import { codFacts, complianceGap, consistencyLabel, delayText, describeEvidence, ratioAsPercent, show, showQuantity, valueShower } from "../findings/format";
import styles from "./review.module.css";
import { t } from "./format";

type ChecklistItem = components["schemas"]["ChecklistItem"];
type FindingDetail = components["schemas"]["FindingDetail"];

// The mark inside the black verdict bar (wireframe v3 .qvb).
const MARK: Record<Verdict, string> = { normal: "✓", caution: "!", suspected_breach: "!", undeterminable: "?" };

// One step of the evidence timeline (wireframe v3 .qev): numbered black dot on a grey rail.
export function Basis({ steps }: { steps: readonly { title: string; body: ReactNode }[] }) {
  return (
    <ol className={styles.qev}>
      {steps.map((s, i) => (
        <li key={s.title}>
          <div className={styles.qevh}>
            <span aria-hidden="true">{i + 1}</span>
            {s.title}
          </div>
          <div className={styles.qevb}>{s.body}</div>
        </li>
      ))}
    </ol>
  );
}

function basisOf(f: FindingDetail): { title: string; body: ReactNode }[] {
  const steps: { title: string; body: ReactNode }[] = [];
  const clauses = f.evidence.filter((e) => e.kind === "clause");
  if (clauses.length > 0)
    steps.push({
      title: t("b_contract"),
      body: clauses.map((e) => (
        <div key={e.evidence_id} className={styles.rule} data-evidence-kind="clause">
          <p className={styles.ruleSrc}>{describeEvidence(e)}</p>
          <ColumnHeads />
          <ClauseText view="both" excerpt={e.excerpt} translation={{ status: e.translation_status, text_ko: e.translation_ko }} />
        </div>
      )),
    });
  const cells = f.evidence.filter((e) => e.kind === "model_cell");
  if (f.consistency?.model_value != null || cells.length > 0)
    steps.push({
      title: t("b_model"),
      body: (
        <p className={styles.qv}>
          {valueShower(f)(f.consistency?.model_value)}
          {cells.map((e) => (
            <span key={e.evidence_id} className={styles.cell}>
              {describeEvidence(e)}
            </span>
          ))}
        </p>
      ),
    });
  const rows = f.evidence.filter((e) => e.kind === "actual_row");
  if (f.compliance?.value != null)
    steps.push({
      title: t("b_actual"),
      body: (
        <p className={styles.qv}>
          <strong>{valueShower(f)(codFacts(f)?.actualCod ?? f.compliance.value)}</strong>
          {rows.length > 0 ? <span className={runStyles.muted}> · {rows.map((e) => describeEvidence(e)).join(" · ")}</span> : null}
        </p>
      ),
    });
  const calc = f.compliance?.calc;
  if (calc)
    steps.push({
      title: t("b_calc"),
      body: (
        <pre className={styles.calc} data-calc={calc.formula_id}>
          {[
            `${nameOr(LABELS_KO.formula_name, calc.formula_id)}${calc.formula_version ? ` · ${calc.formula_version}` : ""}`,
            ...calc.inputs.map((i) => `${nameOr(LABELS_KO.calc_value, i.name)} = ${show(i.value)}${calcInputUnit(i.name, i.unit) ? ` ${calcInputUnit(i.name, i.unit)}` : ""}`),
            `→ ${show(calc.result)}`,
          ].join("\n")}
        </pre>
      ),
    });
  const ex = f.explanation;
  const hypotheses = ex?.hypotheses ?? [];
  const questions = ex?.questions ?? [];
  if (hypotheses.length > 0)
    steps.push({
      title: t("b_hypotheses"),
      body: (
        <ul className={styles.plain}>
          {hypotheses.map((h) => (
            <li key={h.text}>
              {readableCodes(h.text)} · <strong>{labelFor("hypothesis_outcome", h.outcome)}</strong>
            </li>
          ))}
          {ex?.residual_ratio != null ? <li className={runStyles.muted}>{fill(t("b_residual"), { value: ratioAsPercent(ex.residual_ratio) })}</li> : null}
        </ul>
      ),
    });
  if (questions.length > 0)
    steps.push({
      title: t("b_questions"),
      body: (
        <ul className={styles.plain}>
          {questions.map((q) => (
            <li key={q}>{readableCodes(q)}</li>
          ))}
        </ul>
      ),
    });
  steps.push({
    title: t("b_verdict"),
    body: (
      <p className={styles.qv}>
        <Badge verdict={f.verdict} /> {complianceGap(f) ?? (f.deviation ? showQuantity(f.deviation) : "")}
      </p>
    ),
  });
  return steps;
}

function Card({ rid, item, f, failed, onRetry, canReview, editable, onNext, hasLeft }: { rid: string; item: ChecklistItem; f: FindingDetail | undefined; failed: boolean; onRetry: () => void; canReview: boolean; editable: boolean; onNext: () => void; hasLeft: boolean }) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const [disagreeing, setDisagreeing] = useState(false);
  const save = useMutation({
    mutationFn: (status: "agreed" | "disagreed") =>
      api.put("/v1/runs/{rid}/checklist/{fid}", {
        params: { rid, fid: item.finding_id },
        // The contract needs a note for both outcomes (05 §2.5); only a disagreement makes the reviewer write one.
        body: { status, note: status === "disagreed" ? note.trim() : t("agreed_default_note") },
      }),
    onSuccess: async () => {
      setDisagreeing(false);
      setNote("");
      // The "what is left" line above the steps reads the run too, so it is refreshed with the list.
      await Promise.all([qc.invalidateQueries({ queryKey: ["checklist", rid] }), qc.invalidateQueries({ queryKey: ["run", rid] })]);
      onNext();
    },
  });
  const memoEmpty = note.trim() === "";
  // Marks and evidence come with the detail; nothing can be confirmed before they are on screen.
  const disabled = !canReview || !editable || save.isPending || f === undefined;
  const done = item.status !== "unchecked";
  const verdict = f?.verdict;
  const reasons = f?.reason_codes.map((c) => labelFor("reason_code", c)).join(" · ") ?? "";
  const modelValue = f?.consistency?.model_value;
  // Date items (COD): base is the contract date, actual the real date, deviation the delay (the plain value/threshold are 0 there).
  const cod = f ? codFacts(f) : null;
  return (
    <article className={styles.qitem} data-item={item.item_key} data-status={item.status} aria-label={rowTitle(item.item_key, item.title)}>
      <div className={styles.qch}>
        {verdict ? <Badge verdict={verdict} /> : null}
        {f?.consistency ? <span className={styles.qrefs}>{consistencyLabel(f.consistency.result)}</span> : null}
        {f ? <FlagBadges flags={f.flags} /> : null}
      </div>
      <h3>{rowTitle(item.item_key, item.title)}</h3>
      {f ? (
        <>
          <div className={styles.qtop}>
            <div className={styles.qres}>
              <b>{t("result_title")}</b>
              <div className={styles.qvb}>
                <i aria-hidden="true">{MARK[f.verdict]}</i>
                <Badge verdict={f.verdict} onDark />
              </div>
              <dl>
                <div>
                  <dt>{t("base_value")}</dt>
                  <dd>{cod ? show(cod.contractCod) : valueShower(f)(f.compliance?.threshold ?? f.consistency?.contract_value)}</dd>
                </div>
                <div>
                  <dt>{t("model_assume")}</dt>
                  <dd>{valueShower(f)(modelValue)}</dd>
                </div>
                <div>
                  <dt>{t("actual_value")}</dt>
                  <dd className={styles.big}>{cod ? show(cod.actualCod) : f.compliance?.value != null ? valueShower(f)(f.compliance.value) : <span className={runStyles.muted}>{t("na")}</span>}</dd>
                </div>
                <div>
                  <dt>{t("deviation")}</dt>
                  <dd>{cod ? show(delayText(cod.delayDays)) : f.deviation ? showQuantity(f.deviation) : showQuantity(f.compliance?.margin)}</dd>
                </div>
              </dl>
            </div>
            <div className={styles.qai}>
              <b>{t("reason_title")}</b>
              <p>{reasons === "" ? t("reason_none") : reasons}</p>
            </div>
          </div>
          <h4 className={styles.qevt}>{t("basis_title")}</h4>
          <Basis steps={basisOf(f)} />
        </>
      ) : failed ? (
        <p role="alert" className={runStyles.error}>
          {t("detail_error")}{" "}
          <Button onClick={onRetry}>{t("detail_retry")}</Button>
        </p>
      ) : (
        <p role="status">{t("loading")}</p>
      )}
      <div className={styles.qact}>
        {done ? (
          <>
            <p className={styles.okline} data-done={item.status}>
              {item.status === "disagreed" ? fill(t("disagreed_line"), { note: item.note ?? "" }) : t("checked_ok")}
            </p>
            {hasLeft ? (
              <Button kind="primary" onClick={onNext}>
                {t("next_left")}
              </Button>
            ) : null}
          </>
        ) : disagreeing ? (
          <div>
            <label className={styles.noField}>
              <span>{t("disagree_title")}</span>
              <textarea className={styles.memo} value={note} onChange={(e) => setNote(e.target.value)} aria-label={`${rowTitle(item.item_key, item.title)} ${t("memo_label")}`} />
            </label>
            {memoEmpty ? <p className={styles.hint}>{t("memo_required")}</p> : null}
            <div className={styles.row}>
              <Button kind="primary" disabled={memoEmpty || disabled} onClick={() => save.mutate("disagreed")}>
                {t("disagree_submit")}
              </Button>
              <Button onClick={() => setDisagreeing(false)}>{t("disagree_cancel")}</Button>
            </div>
          </div>
        ) : (
          <div className={styles.qbtns}>
            <span className={runStyles.muted}>{t("confirm_line")}</span>
            <div className={styles.row}>
              <Button disabled={disabled} onClick={() => setDisagreeing(true)}>
                {t("disagree")}
              </Button>
              <Button kind="primary" disabled={disabled} onClick={() => save.mutate("agreed")}>
                {t("agree_next")}
              </Button>
            </div>
          </div>
        )}
        {save.isError ? (
          <p role="alert" className={runStyles.error}>
            {errorText(save.error, save.error instanceof ApiError && save.error.status === 409 ? t("conflict_item") : t("save_error"))}
          </p>
        ) : null}
      </div>
    </article>
  );
}

// Checklist (wireframe v3 SC-10 qStep3): one card at a time, chosen from the row of check boxes.
export function ChecklistScreen({ rid }: { rid: string }) {
  const { session } = useSession();
  const canReview = hasRole(session?.user.role, "reviewer");
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const run = useQuery({ queryKey: ["run", rid], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }) });
  const list = useQuery({ queryKey: ["checklist", rid], queryFn: () => api.get("/v1/runs/{rid}/checklist", { params: { rid } }) });
  const findings = useQuery({ queryKey: ["findings", rid, "", "", ""], queryFn: () => api.get("/v1/runs/{rid}/findings", { params: { rid } }) });
  const items = list.data?.items ?? [];
  const left = items.filter((i) => i.status === "unchecked");
  // The chosen card lives in the URL; without one, the first unchecked card (or the first) opens.
  const picked = search.get("item");
  const current = items.find((i) => i.finding_id === picked) ?? left[0] ?? items[0];
  const detail = useQuery({
    queryKey: ["finding", current?.finding_id],
    enabled: current !== undefined,
    queryFn: () => api.get("/v1/findings/{fid}", { params: { fid: current?.finding_id ?? "" } }),
  });
  const editable = run.data?.status === "waiting_review";
  const all = findings.data?.items ?? [];

  function pick(fid: string | null) {
    const next = new URLSearchParams(search.toString());
    if (fid === null) next.delete("item");
    else next.set("item", fid);
    const qs = next.toString();
    router.replace(qs === "" ? pathname : `${pathname}?${qs}`);
  }

  const content = (
    <>
      {list.isPending || run.isPending ? <p role="status">{t("loading")}</p> : null}
      {list.isError || run.isError ? (
        <p role="alert" className={runStyles.error}>
          {t("load_error")}
        </p>
      ) : null}
      {run.data && list.data ? (
        <section className={styles.qwrap}>
          <div className={styles.q3h}>
            <h2>{t("checklist_title")}</h2>
            <div className={styles.qchecks} role="group" aria-label={t("pick_item")}>
              {items.map((i, n) => {
                const ok = i.status !== "unchecked";
                const on = i.finding_id === current?.finding_id;
                return (
                  <button
                    key={i.finding_id}
                    type="button"
                    className={`${styles.qck} ${on ? styles.qckOn : ""} ${ok ? styles.qckOk : ""}`}
                    aria-current={on ? "true" : undefined}
                    aria-label={`${fill(t("item_label"), { n: n + 1, title: rowTitle(i.item_key, i.title) })}${ok ? ` · ${t("item_checked")}` : ""}`}
                    onClick={() => pick(i.finding_id)}
                  >
                    <span className={styles.qbox} aria-hidden="true">
                      {ok ? "✓" : ""}
                    </span>
                    <span className={styles.qcl}>{rowTitle(i.item_key, i.title)}</span>
                  </button>
                );
              })}
            </div>
          </div>
          {!canReview ? <p className={runStyles.notice}>{t("reviewer_only")}</p> : null}
          {!editable ? <p className={runStyles.warn}>{t("not_waiting")}</p> : null}
          {current ? (
            <Card
              key={`${current.finding_id}-${current.status}`}
              rid={rid}
              item={current}
              f={detail.data}
              failed={detail.isError}
              onRetry={() => void detail.refetch()}
              canReview={canReview}
              editable={editable}
              hasLeft={left.some((i) => i.finding_id !== current.finding_id)}
              onNext={() => pick(null)}
            />
          ) : (
            <p>{t("no_items")}</p>
          )}
          <div className={styles.allBar}>
            <span>{fill(t("all_note"), { normal: all.filter((r) => r.verdict === "normal").length, total: all.length })}</span>
            <Link className={runStyles.ghost} href={`/runs/${rid}/findings`}>
              {t("all_button")}
            </Link>
          </div>
        </section>
      ) : null}
      {list.data?.all_checked ? <StepNext note={t("done_note")} href={`/runs/${rid}/review/decide`} action={t("go_publish")} /> : null}
    </>
  );
  return run.data ? (
    <RunFrame run={run.data} current="checklist">
      {content}
    </RunFrame>
  ) : (
    <div className={runStyles.page}>{content}</div>
  );
}
