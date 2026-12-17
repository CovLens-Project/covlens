"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { DecisionAction, Verdict, components } from "@covlens/contracts";
import { LABELS_KO } from "@covlens/contracts";
import { Badge, Button, Dialog } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { errorText } from "../../../../../lib/errors";
import { useSession } from "../../../../../lib/auth";
import { fill, metricName } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import { hasRole } from "../../../../../lib/roles";
import { RunFrame } from "../../RunFrame";
import runStyles from "../../runs.module.css";
import styles from "./review.module.css";
import { ACTIONS, EMPTY_REVISION, confirmsRun, REVISION_FIELDS, buildDecisions, crossReferencesOf, leftOutCount, t, targetsFor, type Revision } from "./format";
import { RejectRun } from "./RejectRun";
import { PublishPanel, PublishedLine, ReportSummary } from "./PublishPanel";

type ReviewRequestOut = components["schemas"]["ReviewRequestOut"];

const DOCUMENT_ROLES = Object.keys(LABELS_KO.document_role);
const isVerdict = (v: unknown): v is Verdict => typeof v === "string" && v in LABELS_KO.verdict;

type PreviewResult = { item_key: string; verdict: Verdict };

// Real previews (review_view): an interpretation lists per-item verdicts, a version conflict gives its valid period.
function previewResults(preview: Record<string, unknown> | null | undefined): PreviewResult[] {
  const raw = preview?.results;
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((r: unknown) => {
    const x = r as { item_key?: unknown; verdict?: unknown };
    return typeof x.item_key === "string" && isVerdict(x.verdict) ? [{ item_key: x.item_key, verdict: x.verdict }] : [];
  });
}

function periodOf(preview: Record<string, unknown> | null | undefined): string | null {
  const from = typeof preview?.valid_from === "string" ? preview.valid_from : null;
  const to = typeof preview?.valid_to === "string" ? preview.valid_to : null;
  return from || to ? `${from ?? ""} ~ ${to ?? ""}` : null;
}

// `why` is a code (pending_approval, cross_reference_mismatch, ...); an unknown one is shown as sent.
// Backend `why` is a code, "validation_failed: <codes>", or, for an ambiguous rule, the model's
// own note; a code gets its label and anything else is shown as written.
function whyText(why: string): string {
  const table = LABELS_KO.request_why as Record<string, string>;
  const code = (why.split(":", 1)[0] ?? why).trim();
  return table[why] ?? table[code] ?? why;
}

function RequestCard({ req }: { req: ReviewRequestOut }) {
  const xrefs = crossReferencesOf(req);
  return (
    <li className={styles.req} data-request={req.kind}>
      <strong>
        {labelFor("review_request_kind", req.kind)} · {req.title}
      </strong>
      <p className={runStyles.muted}>
        {t("request_why")}: {whyText(req.why)}
      </p>
      {xrefs.length > 0 ? (
        <ul className={runStyles.list} aria-label={t("xref_title")}>
          {xrefs.map((x, i) => (
            <li key={`${x.clause_no}-${i}`} data-xref="mismatch">
              {x.clause_no ? (
                <span>
                  {t("xref_clause")} {x.clause_no}
                </span>
              ) : null}
              {x.written ? (
                <span>
                  {" "}
                  · {t("xref_written")}: {x.written}
                </span>
              ) : null}
              {x.suggested ? (
                <span>
                  {" "}
                  · {t("xref_suggested")}: {x.suggested}
                </span>
              ) : null}
              {x.expected ? (
                <span>
                  {" "}
                  · {t("xref_expected")}: {x.expected}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      <p className={runStyles.muted}>{fill(t("request_evidence"), { n: req.evidence?.length ?? 0 })}</p>
      {req.options.length > 0 ? (
        <ul className={runStyles.list}>
          {req.options.map((o) => {
            const results = previewResults(o.preview);
            const period = periodOf(o.preview);
            return (
              <li key={o.value}>
                {o.label}
                {period ? <span className={runStyles.muted}> · {period}</span> : null}
                {results.map((r) => (
                  <span key={r.item_key} className={runStyles.muted}>
                    {" "}
                    · {t("request_preview")} {rowTitle(r.item_key, metricName(r.item_key))} <Badge verdict={r.verdict} />
                  </span>
                ))}
              </li>
            );
          })}
        </ul>
      ) : null}
    </li>
  );
}

export function DecisionScreen({ rid }: { rid: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const { session } = useSession();
  const canDecide = hasRole(session?.user.role, "reviewer");
  const canResume = hasRole(session?.user.role, "operator");
  const run = useQuery({ queryKey: ["run", rid], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }) });
  const review = useQuery({ queryKey: ["review", rid], queryFn: () => api.get("/v1/runs/{rid}/review", { params: { rid } }) });
  const checklist = useQuery({ queryKey: ["checklist", rid], queryFn: () => api.get("/v1/runs/{rid}/checklist", { params: { rid } }) });
  const [action, setAction] = useState<DecisionAction>("approve");
  const [reason, setReason] = useState("");
  // null = untouched: an approve starts with every waiting request selected.
  const [picked, setPicked] = useState<string[] | null>(null);
  const [options, setOptions] = useState<Record<string, string>>({});
  const [supplements, setSupplements] = useState<string[]>([]);
  const [revision, setRevision] = useState<Revision>(EMPTY_REVISION);
  const [confirming, setConfirming] = useState(false);

  const requests = review.data?.requests ?? [];
  const candidates = targetsFor(action, requests);
  const targets = picked ?? (action === "approve" ? candidates.map((r) => r.id) : []);
  const built = buildDecisions({ action, reason, targets, options, supplements, revision }, requests);
  const leftOut = leftOutCount(action, requests, targets);
  const locked = review.data?.locked ?? true;
  const waiting = run.data?.status === "waiting_review";
  const awaitingSupplement = run.data?.status === "waiting_supplement";
  const publishing = run.data?.status === "waiting_publish";
  const published = run.data?.status === "published";
  const left = (checklist.data?.items ?? []).filter((i) => i.status === "unchecked").length;
  const blocked = !canDecide || locked || !waiting;
  const selected = requests.filter((r) => targets.includes(r.id));
  // D-43 (4): approving a missing_type request means "no such clause in these documents".
  const confirmsMissing = action === "approve" && selected.some((r) => r.kind === "missing_type");
  const confirmingRun = confirmsRun(action, requests);
  const actionName = confirmingRun ? t("action_confirm_run") : confirmsMissing ? t("action_missing_type_confirm") : labelFor("decision_action", action);

  const submit = useMutation({
    mutationFn: (decisions: components["schemas"]["DecisionIn"][]) => api.post("/v1/runs/{rid}/decisions", { params: { rid }, body: { decisions } }),
    onSuccess: async (out) => {
      await Promise.all([qc.invalidateQueries({ queryKey: ["run", rid] }), qc.invalidateQueries({ queryKey: ["review", rid] })]);
      // 05 §2.5: a general supplement stops at waiting_supplement; stay here so the resume button is in reach.
      if (out.status !== "waiting_supplement") router.push(`/runs/${rid}/progress`);
    },
    onError: () => Promise.all([qc.invalidateQueries({ queryKey: ["run", rid] }), qc.invalidateQueries({ queryKey: ["review", rid] })]),
    onSettled: () => setConfirming(false),
  });
  const resume = useMutation({
    mutationFn: () => api.post("/v1/runs/{rid}:resume-after-supplement", { params: { rid } }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["run", rid] });
      router.push(`/runs/${rid}/progress`);
    },
  });

  function pickAction(next: DecisionAction) {
    setAction(next);
    setPicked(null);
    setOptions({});
    setSupplements([]);
    setRevision(EMPTY_REVISION);
  }
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  const submitError = !submit.isError ? null : submit.error instanceof ApiError && submit.error.status === 403 ? t("forbidden") : errorText(submit.error, t("submit_error"));

  const content = (
    <section className={runStyles.panel}>
      <h1 className={runStyles.panelTitle}>{labelFor("review", "decide_title")}</h1>
      {run.isPending || review.isPending ? <p role="status">{t("loading")}</p> : null}
      {run.isError || review.isError ? (
        <p role="alert" className={runStyles.error}>
          {t("load_error")}
        </p>
      ) : null}
      {run.data && review.data ? (
        <>
          <ReportSummary run={run.data} editHref={publishing && canDecide ? `/runs/${rid}/report` : undefined} />
          {checklist.data ? (
            left > 0 ? (
              <p className={runStyles.error}>{fill(t("left_line"), { count: left })}</p>
            ) : (
              <p className={styles.okline}>{fill(t("all_checked_line"), { total: checklist.data.total })}</p>
            )
          ) : null}
          {locked && waiting ? (
            <p className={runStyles.warn} role="status">
              {t("locked")}{" "}
              <Link className={runStyles.link} href={`/runs/${rid}/review`}>
                {t("back_checklist")}
              </Link>
            </p>
          ) : null}
          {!canDecide ? <p className={runStyles.notice}>{t("reviewer_only")}</p> : null}
          {awaitingSupplement ? (
            <section className={runStyles.panel} aria-label={t("supplement_waiting_short")}>
              <p className={runStyles.warn} role="status">
                {t("supplement_waiting")}
              </p>
              {canResume ? (
                <Button kind="primary" disabled={resume.isPending} onClick={() => resume.mutate()}>
                  {t("resume_supplement")}
                </Button>
              ) : (
                <p className={runStyles.notice}>{t("reviewer_only")}</p>
              )}
              {resume.isError ? (
                <p role="alert" className={runStyles.error}>
                  {errorText(resume.error, t("resume_error"))}
                </p>
              ) : null}
              <RejectRun run={run.data} canReject={canDecide} />
            </section>
          ) : null}
          {!waiting && !publishing && !published && !awaitingSupplement ? <p className={runStyles.warn}>{t("not_waiting")}</p> : null}
          {publishing ? <PublishPanel run={run.data} canPublish={canDecide} /> : null}
          {published ? <PublishedLine run={run.data} /> : null}
        </>
      ) : null}
      {run.data && review.data && waiting ? (
        <>
          <section className={styles.subPanel}>
            <h2>{t("requests_title")}</h2>
            {requests.length === 0 ? (
              <p>{t("requests_none")}</p>
            ) : (
              <ul className={styles.items}>
                {requests.map((r) => (
                  <RequestCard key={r.id} req={r} />
                ))}
              </ul>
            )}
          </section>
          <section className={styles.subPanel}>
            <fieldset className={styles.fieldset}>
              <legend>{t("decision_panel")}</legend>
              <div className={styles.actionRow}>
                {ACTIONS.map((a) => (
                  <label key={a} className={styles.actionBtn} data-action={a}>
                    <input type="radio" name="action" value={a} checked={action === a} onChange={() => pickAction(a)} disabled={blocked} />
                    {labelFor("decision_action", a)}
                  </label>
                ))}
              </div>
              <p className={styles.hint}>{t(confirmingRun ? "help_confirm_run" : `help_${action}`)}</p>
              {confirmsMissing ? <p className={styles.hint}>{t("help_approve_missing_type")}</p> : null}
            </fieldset>

            {!confirmingRun && (action === "approve" || action === "revise" || action === "reject") ? (
              <fieldset className={styles.fieldset}>
                <legend>{t(`target_${action}`)}</legend>
                {candidates.length === 0 ? <p className={styles.hint}>{t("target_none")}</p> : null}
                <div className={styles.choices}>
                  {candidates.map((r) => (
                    <label key={r.id} className={styles.choice}>
                      <input
                        type={action === "revise" ? "radio" : "checkbox"}
                        name="target"
                        checked={targets.includes(r.id)}
                        disabled={blocked}
                        onChange={() => setPicked(action === "revise" ? [r.id] : toggle(targets, r.id))}
                      />
                      <span>
                        {labelFor("review_request_kind", r.kind)} · {r.title}
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>
            ) : null}
            {action === "approve" && leftOut > 0 ? (
              <p className={runStyles.warn} role="status">
                {fill(t("left_out_warning"), { n: leftOut })}
              </p>
            ) : null}
            {action === "approve"
              ? selected
                  .filter((r) => r.options.length > 0)
                  .map((r) => (
                    <fieldset key={r.id} className={styles.fieldset}>
                      <legend>
                        {t("option_title")} · {r.title}
                      </legend>
                      <div className={styles.choices}>
                        {r.options.map((o) => (
                          <label key={o.value} className={styles.choice}>
                            <input type="radio" name={`option-${r.id}`} value={o.value} checked={options[r.id] === o.value} onChange={() => setOptions({ ...options, [r.id]: o.value })} disabled={blocked} />
                            <span>{o.label}</span>
                          </label>
                        ))}
                      </div>
                    </fieldset>
                  ))
              : null}
            {action === "revise" ? (
              <fieldset className={styles.fieldset}>
                <legend>{t("revise_title")}</legend>
                <div className={styles.choices}>
                  {REVISION_FIELDS.map((f) => (
                    <div key={f}>
                      <label className={runStyles.field}>
                        {t(f === "formula_id" ? "f_formula" : `f_${f}`)}
                        <input value={revision[f]} onChange={(e) => setRevision({ ...revision, [f]: e.target.value })} disabled={blocked} />
                      </label>
                      {f === "threshold" ? <small className={styles.hint}>{t("f_threshold_hint")}</small> : null}
                    </div>
                  ))}
                </div>
              </fieldset>
            ) : null}
            {action === "supplement" ? (
              <fieldset className={styles.fieldset}>
                <legend>{t("supplement_title")}</legend>
                <div className={styles.choices}>
                  {DOCUMENT_ROLES.map((r) => (
                    <label key={r} className={styles.choice}>
                      <input type="checkbox" checked={supplements.includes(r)} onChange={() => setSupplements(toggle(supplements, r))} disabled={blocked} />
                      <span>{labelFor("document_role", r)}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
            ) : null}

            <label className={runStyles.field}>
              {t("reason_label")}
              <textarea className={styles.memo} value={reason} onChange={(e) => setReason(e.target.value)} disabled={blocked} />
            </label>
            {"error" in built ? <p className={styles.hint}>{t(built.error)}</p> : null}
            {submitError ? (
              <p role="alert" className={runStyles.error}>
                {submitError}
              </p>
            ) : null}
            <div className={styles.actions}>
              <Link className={runStyles.link} href={`/runs/${rid}/review`}>
                {t("back_checklist")}
              </Link>
              <Button kind="primary" disabled={blocked || "error" in built || submit.isPending} onClick={() => setConfirming(true)}>
                {confirmingRun ? t("confirm_run") : t("submit")}
              </Button>
            </div>
          </section>
          <Dialog
            open={confirming}
            title={t("confirm_title")}
            confirmLabel={t("confirm_submit")}
            cancelLabel={t("confirm_cancel")}
            confirmDisabled={"error" in built || submit.isPending}
            onCancel={() => setConfirming(false)}
            onConfirm={() => {
              if ("decisions" in built) submit.mutate(built.decisions);
            }}
          >
            <p>{fill(t("confirm_body"), { action: actionName })}</p>
            {leftOut > 0 ? <p className={runStyles.warn}>{fill(t("left_out_warning"), { n: leftOut })}</p> : null}
            {confirmsMissing ? <p>{t("confirm_missing_type_note")}</p> : null}
            <p className={runStyles.muted}>{reason.trim()}</p>
          </Dialog>
        </>
      ) : null}
    </section>
  );
  return run.data ? (
    <RunFrame run={run.data} current="decide">
      {content}
    </RunFrame>
  ) : (
    <div className={runStyles.page}>{content}</div>
  );
}
