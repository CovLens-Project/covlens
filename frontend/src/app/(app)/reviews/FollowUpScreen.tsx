"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { LABELS_KO, type components } from "@covlens/contracts";
import { Badge, Button, Table, useCrumbs } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { ApiError, api } from "../../../lib/api";
import { isSystemActor } from "../../../lib/audit";
import { useSession } from "../../../lib/auth";
import { fill, formatDateTime, nameOr } from "../../../lib/format";
import { readableCodes } from "../../../lib/codeWords";
import { rowTitle } from "../../../lib/rowTitle";
import { hasRole } from "../../../lib/roles";
import { ClauseText, ColumnHeads } from "../projects/[pid]/ClauseTextView";
import { AssetThumb } from "../projects/AssetThumb";
import { Basis } from "../runs/[rid]/review/ChecklistScreen";
import reviewStyles from "../runs/[rid]/review/review.module.css";
import { describeEvidence } from "../runs/[rid]/findings/format";
import { stateOf, t, TONE } from "./format";
import styles from "./inbox.module.css";

type FollowUpDetail = components["schemas"]["FollowUpDetail"];
type FollowUpPatch = components["schemas"]["FollowUpPatch"];
type FollowUpFinding = components["schemas"]["FollowUpFinding"];
type Hypothesis = components["schemas"]["Hypothesis"];
type AssetType = components["schemas"]["AssetType"];

const CAUSE_STATUS = LABELS_KO.cause_status as Record<string, string>;
const REASONS = LABELS_KO.reason_code as Record<string, string>;

// The snapshot stores a finding's reason codes as "A, B"; show their names and leave any other text as it is.
const reasonsText = (note: string | null | undefined): string => (note ?? "").split(", ").filter(Boolean).map((c) => nameOr(REASONS, c.trim())).join(" · ");

// The log's lines come from the server as "owner: a -> b", "due_date: a -> b" and "reopened"; the field names read in Korean.
const LOG_CHANGE = /^(owner|due_date): (.*) -> (.*)$/;
export function logText(text: string): string {
  const m = LOG_CHANGE.exec(text);
  if (m) return fill(t("log_change"), { field: t(m[1] === "owner" ? "owner" : "due"), from: m[2] ?? "", to: m[3] ?? "" });
  return text === "reopened" ? t("log_reopened") : text;
}

// The log's actor is a user id or system:<node>; the name is not in the response, so people read as "담당자".
const logActor = (actor: string): string => (isSystemActor(actor) ? t("log_system") : t("log_person"));

// Wireframe v3 fuBasis: where it came from, who set it, findings, cause, contract basis, reviewer comment.
function basisOf(f: FollowUpDetail): { title: string; body: ReactNode }[] {
  const steps: { title: string; body: ReactNode }[] = [];
  steps.push({
    title: t("b_origin"),
    body: (
      <p>
        {fill(t("b_origin_line"), { period: f.period_label, run: f.run_no, version: f.report_version })}
        {f.published_at ? fill(t("b_published"), { at: formatDateTime(f.published_at) }) : null}{" "}
        <Link className={styles.link} href={`/reports?project=${f.project.id}`}>
          {t("view_report")}
        </Link>
      </p>
    ),
  });
  steps.push({ title: t("b_who"), body: <p>{labelFor("follow_up_source", f.source)}</p> });
  const findings = f.findings ?? [];
  if (findings.length > 0)
    steps.push({
      title: f.linked ? t("b_findings_linked") : t("b_findings"),
      body: (
        <Table<FollowUpFinding>
          columns={[
            { key: "item", header: t("col_f_item"), render: (x) => x.display_title ?? rowTitle(x.title, x.title) },
            { key: "verdict", header: t("col_f_verdict"), render: (x) => <Badge verdict={x.verdict} inTable /> },
            { key: "note", header: t("col_f_note"), render: (x) => reasonsText(x.note) },
          ]}
          rows={findings}
          rowKey={(x) => x.title}
          emptyText=""
        />
      ),
    });
  const hyps = f.hypotheses ?? [];
  if (f.cause_status || f.cause_note || hyps.length > 0)
    steps.push({
      title: f.linked ? t("b_cause_linked") : t("b_cause"),
      body: (
        <>
          {f.cause_status ? (
            <p>
              <b>{nameOr(CAUSE_STATUS, f.cause_status)}</b>
            </p>
          ) : null}
          {f.cause_note ? <p>{f.cause_note}</p> : null}
          {hyps.length > 0 ? (
            <Table<Hypothesis>
              columns={[
                { key: "h", header: t("col_h"), render: (h) => readableCodes(h.text) },
                { key: "r", header: t("col_h_result"), render: (h) => <span className={styles.tag}>{labelFor("hypothesis_outcome", h.outcome)}</span> },
                { key: "d", header: t("col_h_data"), render: (h) => (h.evidence ?? []).map(describeEvidence).join(" · ") },
              ]}
              rows={hyps}
              rowKey={(h) => h.text}
              emptyText=""
            />
          ) : null}
        </>
      ),
    });
  const clauses = (f.evidence ?? []).filter((e) => e.kind === "clause");
  if (clauses.length > 0)
    steps.push({
      title: t("b_rules"),
      body: clauses.map((e) => (
        <div key={e.evidence_id} className={reviewStyles.rule} data-evidence-kind="clause">
          <p className={reviewStyles.ruleSrc}>{describeEvidence(e)}</p>
          <ColumnHeads />
          <ClauseText view="both" excerpt={e.excerpt} translation={{ status: e.translation_status, text_ko: e.translation_ko }} />
        </div>
      )),
    });
  if (f.review_comment) steps.push({ title: t("b_comment"), body: <p>{f.review_comment}</p> });
  return steps;
}

function Editor({ f, canEdit, assetType }: { f: FollowUpDetail; canEdit: boolean; assetType: AssetType | undefined }) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const [hint, setHint] = useState<string | null>(null);
  const patch = useMutation({
    mutationFn: (body: FollowUpPatch) => api.patch("/v1/follow-ups/{fuid}", { params: { fuid: f.id }, body }),
    onSuccess: (next) => {
      qc.setQueryData(["follow-up", f.id], next);
      void qc.invalidateQueries({ queryKey: ["follow-ups"] });
      setNote("");
      setHint(null);
    },
  });
  const done = f.status === "done";
  const field = (key: "owner" | "due_date") => {
    const value = f[key] ?? "";
    if (done || !canEdit) return <span className={styles.ro}>{value || t("unset")}</span>;
    return (
      <input
        key={`${key}-${value}`}
        type={key === "due_date" ? "date" : "text"}
        defaultValue={value}
        placeholder={t("unset")}
        aria-label={t(key === "owner" ? "owner" : "due")}
        onBlur={(e) => {
          const v = e.target.value.trim();
          if (v !== value) patch.mutate({ [key]: v || null });
        }}
      />
    );
  };
  const submit = (close: boolean) => {
    const text = note.trim();
    if (!text) {
      setHint(t(close ? "need_close_note" : "need_note"));
      return;
    }
    patch.mutate(close ? { status: "done", note: text } : { note: text });
  };
  const log = f.log ?? [];
  const s = stateOf(f);
  return (
    <>
      <section className={styles.panel}>
        <div className={styles.row}>
          <span className={styles.tag} data-tone={TONE[s]}>
            {t(s)}
          </span>
          <span className={styles.asset}>
            <AssetThumb type={assetType} /> {f.project.name}
          </span>
        </div>
        <h2 className={styles.dtitle}>{f.title}</h2>
        <div className={styles.grid}>
          <label className={styles.field}>
            <span>{t("owner")}</span>
            {field("owner")}
          </label>
          <label className={styles.field}>
            <span>{t("due")}</span>
            {field("due_date")}
          </label>
        </div>
      </section>
      <section className={styles.panel} aria-labelledby="fu-basis">
        <h2 id="fu-basis">{t("basis")}</h2>
        <Basis steps={basisOf(f)} />
      </section>
      <section className={styles.panel} aria-labelledby="fu-log">
        <h2 id="fu-log">
          {t("log")} <small>{fill(t("log_count"), { count: log.length })}</small>
        </h2>
        {log.length > 0 ? (
          <ol className={styles.log}>
            {log.map((x, i) => (
              <li key={`${x.at}-${i}`}>
                <small>
                  {formatDateTime(x.at)} · {logActor(x.actor)}
                </small>
                <span>{logText(x.text)}</span>
              </li>
            ))}
          </ol>
        ) : (
          <p className={styles.note}>{t("log_empty")}</p>
        )}
        {!canEdit ? <p className={styles.note}>{t("reviewer_only")}</p> : null}
        {canEdit && done ? (
          <div className={styles.foot}>
            <Button onClick={() => patch.mutate({ status: "open" })} disabled={patch.isPending}>
              {t("reopen")}
            </Button>
          </div>
        ) : null}
        {canEdit && !done ? (
          <>
            <label className={`${styles.field} ${styles.full}`}>
              <span>{t("note")}</span>
              <textarea value={note} placeholder={t("note_ph")} onChange={(e) => setNote(e.target.value)} />
            </label>
            {hint ? (
              <p role="alert" className={styles.error}>
                {hint}
              </p>
            ) : null}
            <div className={styles.foot}>
              <Button onClick={() => submit(false)} disabled={patch.isPending || note.trim() === ""}>
                {t("add_note")}
              </Button>
              <Button kind="primary" onClick={() => submit(true)} disabled={patch.isPending || note.trim() === ""}>
                {t("close")}
              </Button>
            </div>
          </>
        ) : null}
        {patch.isError ? (
          <p role="alert" className={styles.error}>
            {patch.error instanceof ApiError ? patch.error.message : t("save_error")}
          </p>
        ) : null}
      </section>
    </>
  );
}

export function FollowUpScreen({ fuid }: { fuid: string }) {
  const { session } = useSession();
  const canEdit = hasRole(session?.user.role, "reviewer");
  const q = useQuery({ queryKey: ["follow-up", fuid], queryFn: () => api.get("/v1/follow-ups/{fuid}", { params: { fuid } }) });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects", { query: { limit: 500 } }) });
  const assetType = projects.data?.items.find((p) => p.id === q.data?.project.id)?.profile?.asset_type;
  useCrumbs([{ label: labelFor("nav", "reviews"), href: "/reviews" }, { label: t("crumb") }]);
  return (
    <div className={styles.page}>
      <div className={styles.back}>
        <Link className={styles.btnSmall} href="/reviews">
          {t("back")}
        </Link>
      </div>
      {q.isPending ? <p role="status">{t("loading")}</p> : null}
      {q.isError ? (
        <p role="alert" className={styles.error}>
          {t("load_error")}
        </p>
      ) : null}
      {q.data ? <Editor f={q.data} canEdit={canEdit} assetType={assetType} /> : null}
    </div>
  );
}
