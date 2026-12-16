"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { DecisionAction, Verdict, components } from "@covlens/contracts";
import { LABELS_KO } from "@covlens/contracts";
import { Badge, Button, Dialog } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { useSession } from "../../../../../lib/auth";
import { fill } from "../../../../../lib/format";
import { hasRole } from "../../../../../lib/roles";
import { RunFrame } from "../../RunFrame";
import runStyles from "../../runs.module.css";
import styles from "./review.module.css";
import { ACTIONS, buildDecisions, t, targetsFor } from "./format";
import { PublishPanel, PublishedLine, ReportSummary } from "./PublishPanel";

type ReviewRequestOut = components["schemas"]["ReviewRequestOut"];

const DOCUMENT_ROLES = Object.keys(LABELS_KO.document_role);
const isVerdict = (v: unknown): v is Verdict => typeof v === "string" && v in LABELS_KO.verdict;

function RequestCard({ req }: { req: ReviewRequestOut }) {
  return (
    <li className={styles.req} data-request={req.kind}>
      <strong>
        {labelFor("review_request_kind", req.kind)} · {req.title}
      </strong>
      <p className={runStyles.muted}>
        {t("request_why")}: {req.why}
      </p>
      <p className={runStyles.muted}>
        {fill(t("request_evidence"), { n: req.evidence?.length ?? 0 })}
        {typeof req.impact?.findings === "number" ? ` · ${fill(t("request_impact_findings"), { n: req.impact.findings })}` : ""}
      </p>
      {req.options.length > 0 ? (
        <ul className={runStyles.list}>
          {req.options.map((o) => (
            <li key={o.value}>
              {o.label}
              {isVerdict(o.preview?.verdict) ? (
                <span className={runStyles.muted}>
                  {" "}
                  · {t("request_preview")} <Badge verdict={o.preview.verdict} />
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

export function DecisionScreen({ rid }: { rid: string }) {
  const router = useRouter();
  const { session } = useSession();
  const canDecide = hasRole(session?.user.role, "reviewer");
  const run = useQuery({ queryKey: ["run", rid], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }) });
  const review = useQuery({ queryKey: ["review", rid], queryFn: () => api.get("/v1/runs/{rid}/review", { params: { rid } }) });
  const checklist = useQuery({ queryKey: ["checklist", rid], queryFn: () => api.get("/v1/runs/{rid}/checklist", { params: { rid } }) });
  const [action, setAction] = useState<DecisionAction>("approve");
  const [reason, setReason] = useState("");
  const [targets, setTargets] = useState<string[]>([]);
  const [option, setOption] = useState("");
  const [supplements, setSupplements] = useState<string[]>([]);
  const [confirming, setConfirming] = useState(false);

  const requests = review.data?.requests ?? [];
  const candidates = targetsFor(action, requests);
  const built = buildDecisions({ action, reason, targets, option, supplements }, requests);
  const locked = review.data?.locked ?? true;
  const waiting = run.data?.status === "waiting_review";
  const publishing = run.data?.status === "waiting_publish";
  const published = run.data?.status === "published";
  const left = (checklist.data?.items ?? []).filter((i) => i.status === "unchecked").length;
  const blocked = !canDecide || locked || !waiting;
  const selected = requests.find((r) => targets.includes(r.id));

  const submit = useMutation({
    mutationFn: (decisions: components["schemas"]["DecisionIn"][]) => api.post("/v1/runs/{rid}/decisions", { params: { rid }, body: { decisions } }),
    onSuccess: () => router.push(`/runs/${rid}/progress`),
    onSettled: () => setConfirming(false),
  });

  function pickAction(next: DecisionAction) {
    setAction(next);
    setTargets([]);
    setOption("");
    setSupplements([]);
  }
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  const errorText = !submit.isError
    ? null
    : submit.error instanceof ApiError && submit.error.status === 409
      ? t("locked_conflict")
      : submit.error instanceof ApiError && submit.error.status === 403
        ? t("forbidden")
        : submit.error instanceof ApiError
          ? submit.error.message
          : t("submit_error");

  const content = (
    <>
      {run.isPending || review.isPending ? <p role="status">{t("loading")}</p> : null}
      {run.isError || review.isError ? (
        <p role="alert" className={runStyles.error}>
          {t("load_error")}
        </p>
      ) : null}
      {run.data && review.data ? (
        <>
          <ReportSummary run={run.data} />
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
          {!waiting && !publishing && !published ? <p className={runStyles.warn}>{t("not_waiting")}</p> : null}
          {publishing ? <PublishPanel run={run.data} canPublish={canDecide} /> : null}
          {published ? <PublishedLine run={run.data} /> : null}
        </>
      ) : null}
      {run.data && review.data && waiting ? (
        <>
          <section className={runStyles.panel}>
            <h2 className={runStyles.panelTitle}>{t("requests_title")}</h2>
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
          <section className={runStyles.panel}>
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
              <p className={styles.hint}>{t(`help_${action}`)}</p>
            </fieldset>

            {action === "approve" || action === "revise" || action === "reject" ? (
              <fieldset className={styles.fieldset}>
                <legend>{t(`target_${action}`)}</legend>
                {candidates.length === 0 ? <p className={styles.hint}>{t("target_none")}</p> : null}
                <div className={styles.choices}>
                  {candidates.map((r) => (
                    <label key={r.id} className={styles.choice}>
                      <input
                        type={action === "approve" ? "radio" : "checkbox"}
                        name="target"
                        checked={targets.includes(r.id)}
                        disabled={blocked}
                        onChange={() => {
                          setTargets(action === "approve" ? [r.id] : toggle(targets, r.id));
                          setOption("");
                        }}
                      />
                      <span>
                        {labelFor("review_request_kind", r.kind)} · {r.title}
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>
            ) : null}
            {action === "approve" && selected && selected.options.length > 0 ? (
              <fieldset className={styles.fieldset}>
                <legend>{t("option_title")}</legend>
                <div className={styles.choices}>
                  {selected.options.map((o) => (
                    <label key={o.value} className={styles.choice}>
                      <input type="radio" name="option" value={o.value} checked={option === o.value} onChange={() => setOption(o.value)} disabled={blocked} />
                      <span>{o.label}</span>
                    </label>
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
            {errorText ? (
              <p role="alert" className={runStyles.error}>
                {errorText}
              </p>
            ) : null}
            <div className={styles.actions}>
              <Link className={runStyles.link} href={`/runs/${rid}/review`}>
                {t("back_checklist")}
              </Link>
              <Button kind="primary" disabled={blocked || "error" in built || submit.isPending} onClick={() => setConfirming(true)}>
                {t("submit")}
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
            <p>{fill(t("confirm_body"), { action: labelFor("decision_action", action) })}</p>
            <p className={runStyles.muted}>{reason.trim()}</p>
          </Dialog>
        </>
      ) : null}
    </>
  );
  return run.data ? (
    <RunFrame run={run.data} current="decide">
      {content}
    </RunFrame>
  ) : (
    <div className={runStyles.page}>{content}</div>
  );
}
