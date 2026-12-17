"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { Verdict, components } from "@covlens/contracts";
import { Badge, Button, Dialog } from "../../../../../components/ui";
import { ApiError, api } from "../../../../../lib/api";
import { errorText } from "../../../../../lib/errors";
import { fill, runPeriodText } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import runStyles from "../../runs.module.css";
import styles from "./review.module.css";
import { t } from "./format";
import { RejectRun } from "./RejectRun";
import { WatchlistTable } from "./WatchlistTable";
import { IssueList } from "../report/IssueList";
import { issuesFromDetails } from "../report/draftIssues";

type RunDetail = components["schemas"]["RunDetail"];
type ReportDraft = components["schemas"]["ReportDraft"];
type FollowUp = { item: string; owner: string; due: string };

const SIG_ORDER: readonly Verdict[] = ["suspected_breach", "caution", "undeterminable", "normal"];
// The draft exists once the run has resumed past the reviewer's decision (03 §2.3 draft node).
const HAS_DRAFT: readonly RunDetail["status"][] = ["waiting_publish", "published"];

export function useReportDraft(run: RunDetail) {
  return useQuery({
    queryKey: ["report-draft", run.id],
    enabled: HAS_DRAFT.includes(run.status),
    queryFn: () => api.get("/v1/runs/{rid}/report-draft", { params: { rid: run.id } }),
  });
}

function ReportDialog({ run, draft, onClose }: { run: RunDetail; draft: ReportDraft; onClose: () => void }) {
  return (
    <Dialog open title={fill(t("report_title"), { name: run.project.name, period: runPeriodText(run) })} cancelLabel={t("close")} onCancel={onClose} size="wide">
      <div className={styles.paper}>
        {draft.sections.map((s) => (
          <section key={s.key} data-section={s.key}>
            <h3>{rowTitle(s.key, s.title)}</h3>
            {s.sentences.map((x, i) => (
              <p key={`${s.key}-${i}`}>{x.text}</p>
            ))}
          </section>
        ))}
      </div>
    </Dialog>
  );
}

// Report summary bar (wireframe v3 .rsig): verdict counts on the left, the report version card on the right.
export function ReportSummary({ run, editHref }: { run: RunDetail; editHref?: string }) {
  const draft = useReportDraft(run);
  const [reading, setReading] = useState(false);
  const c = run.counts;
  const total = c.normal + c.caution + c.suspected_breach + c.undeterminable;
  const published = run.status === "published";
  return (
    <div className={styles.rsig} role="group" aria-label={t("sig_label")}>
      <span className={styles.rsiglab}>
        {t("sig_title")}
        <br />
        <b>{fill(t("sig_count"), { count: total })}</b>
      </span>
      {SIG_ORDER.filter((v) => c[v] > 0).map((v) => (
        <div key={v} className={styles.sig} data-verdict-count={v}>
          <b>{c[v]}</b>
          <Badge verdict={v} />
        </div>
      ))}
      <div className={styles.rsigrep}>
        {draft.data ? (
          <>
            <span>
              <span className={styles.tag} data-tone={published ? "ok" : "warn"}>
                {published ? t("published_tag") : draft.data.edited_by ? t("edited_tag") : t("draft_tag")}
              </span>{" "}
              <b>{fill(t("report_ver"), { n: draft.data.version })}</b>
            </span>
            <span className={styles.rsigbtns}>
              {editHref ? (
                <Link className={runStyles.ghost} href={editHref}>
                  {t("go_edit")}
                </Link>
              ) : null}
              <Button onClick={() => setReading(true)}>{t("read_report")}</Button>
            </span>
          </>
        ) : (
          <span className={runStyles.muted}>{draft.isPending && HAS_DRAFT.includes(run.status) ? t("loading") : t("draft_pending")}</span>
        )}
      </div>
      {reading && draft.data ? <ReportDialog run={run} draft={draft.data} onClose={() => setReading(false)} /> : null}
    </div>
  );
}

// Waiting to publish: reviewer opinion, follow-ups, then 승인 및 내부 발행 (wireframe v3 review()).
export function PublishPanel({ run, canPublish }: { run: RunDetail; canPublish: boolean }) {
  const qc = useQueryClient();
  const router = useRouter();
  const draft = useReportDraft(run);
  const [comment, setComment] = useState("");
  const [follow, setFollow] = useState<FollowUp[]>([]);
  const [confirming, setConfirming] = useState(false);
  const publish = useMutation({
    mutationFn: () =>
      api.post("/v1/runs/{rid}:publish", {
        params: { rid: run.id },
        body: {
          comment: comment.trim() === "" ? null : comment.trim(),
          follow_ups: follow.filter((f) => f.item.trim() !== "").map((f) => ({ item: f.item.trim(), owner: f.owner.trim() || null, due: f.due || null })),
        },
      }),
    // 202 `queued`: the worker finishes the publish, so the progress screen is where it shows.
    onSuccess: async () => {
      await Promise.all([qc.invalidateQueries({ queryKey: ["run", run.id] }), qc.invalidateQueries({ queryKey: ["report-draft", run.id] })]);
      router.push(`/runs/${run.id}/progress`);
    },
    // 409s mean the run or the draft moved on; reload both so the panel shows the real state.
    onError: () => Promise.all([qc.invalidateQueries({ queryKey: ["run", run.id] }), qc.invalidateQueries({ queryKey: ["report-draft", run.id] })]),
    onSettled: () => setConfirming(false),
  });
  const gaps = follow.filter((f) => f.item.trim() !== "" && (f.owner.trim() === "" || f.due === "")).length;
  const savedIssues = draft.data?.validation.issues ?? [];
  const refused = publish.error instanceof ApiError && publish.error.code === "DRAFT_HAS_ISSUES" ? issuesFromDetails(publish.error.details) : [];
  // The publish gate checks again, so its list wins over the saved one.
  const issues = refused.length > 0 ? refused : savedIssues;
  const passed = draft.data?.validation.passed === true;
  const blocked = !canPublish || !passed || issues.length > 0 || publish.isPending;
  const set = (i: number, patch: Partial<FollowUp>) => setFollow(follow.map((f, j) => (j === i ? { ...f, ...patch } : f)));

  return (
    <>
      <WatchlistTable items={draft.data?.watchlist ?? []} />
      <section className={runStyles.panel} aria-label={t("comment_title")}>
        <h2 className={runStyles.panelTitle}>{t("comment_title")}</h2>
        <textarea className={styles.memo} aria-label={t("comment_title")} placeholder={t("comment_ph")} value={comment} onChange={(e) => setComment(e.target.value)} disabled={!canPublish} />
      </section>
      <section className={runStyles.panel} aria-label={t("follow_title")}>
        <div className={runStyles.panelHead}>
          <h2>
            {t("follow_title")} {gaps > 0 ? <span className={styles.tag} data-tone="warn">{fill(t("follow_gap"), { count: gaps })}</span> : null}
          </h2>
          <Button onClick={() => setFollow([...follow, { item: "", owner: "", due: "" }])} disabled={!canPublish}>
            {t("add_follow")}
          </Button>
        </div>
        {follow.length === 0 ? (
          <p className={runStyles.muted}>{t("follow_none")}</p>
        ) : (
          <table className={styles.atable}>
            <thead>
              <tr>
                <th>{t("col_no")}</th>
                <th>{t("col_item")}</th>
                <th>{t("col_owner")}</th>
                <th>{t("col_due")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {follow.map((f, i) => (
                <tr key={i} data-gap={f.owner.trim() === "" || f.due === "" ? "true" : undefined}>
                  <td>{i + 1}</td>
                  <td>
                    <input aria-label={t("col_item")} value={f.item} onChange={(e) => set(i, { item: e.target.value })} />
                  </td>
                  <td>
                    <input aria-label={t("col_owner")} placeholder={t("owner_ph")} value={f.owner} onChange={(e) => set(i, { owner: e.target.value })} />
                  </td>
                  <td>
                    <input type="date" aria-label={t("col_due")} value={f.due} onChange={(e) => set(i, { due: e.target.value })} />
                  </td>
                  <td>
                    <Button onClick={() => setFollow(follow.filter((_, j) => j !== i))}>{t("delete")}</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <div className={styles.qpub}>
        <Link className={runStyles.ghost} href={`/runs/${run.id}/audit`}>
          {t("go_audit")}
        </Link>
        <Button kind="primary" disabled={blocked} onClick={() => setConfirming(true)}>
          {t("publish")}
        </Button>
      </div>
      <RejectRun run={run} canReject={canPublish} />
      {draft.isError ? <p role="alert" className={runStyles.error}>{t("draft_error")}</p> : null}
      {issues.length > 0 ? <IssueList issues={issues} sections={draft.data?.sections ?? []} /> : null}
      {publish.isError && refused.length === 0 ? (
        <p role="alert" className={runStyles.error}>
          {errorText(publish.error, t("publish_error"))}
        </p>
      ) : null}
      <Dialog
        open={confirming}
        title={t("publish_confirm_title")}
        confirmLabel={t("publish")}
        cancelLabel={t("confirm_cancel")}
        confirmDisabled={publish.isPending}
        onCancel={() => setConfirming(false)}
        onConfirm={() => publish.mutate()}
      >
        <p>{fill(t("publish_confirm_body"), { n: draft.data?.version ?? 1 })}</p>
        {gaps > 0 ? <p className={runStyles.warn}>{fill(t("publish_confirm_gap"), { count: gaps })}</p> : null}
      </Dialog>
    </>
  );
}

type DueCheck = components["schemas"]["DueCheck"];

// The due period of the same asset that ends soonest after this check's reference date. A period that already has a run is
// not in the due list, so another intake of this same period cannot be mistaken for the next one.
export function nextDuePeriod(run: Pick<RunDetail, "reference_date" | "period">, due: readonly DueCheck[]): DueCheck | undefined {
  return due
    .filter((d) => d.period.end > run.reference_date && !(d.period.start === run.period.start && d.period.end === run.period.end))
    .sort((a, b) => (a.period.end < b.period.end ? -1 : a.period.end > b.period.end ? 1 : 0))[0];
}

export function PublishedLine({ run }: { run: RunDetail }) {
  const draft = useReportDraft(run);
  const due = useQuery({
    queryKey: ["checks-due", { project_id: run.project.id }],
    queryFn: () => api.get("/v1/checks/due", { query: { project_id: run.project.id } }),
  });
  const next = nextDuePeriod(run, due.data?.items ?? []);
  return (
    <p className={styles.pubLine}>
      <span className={styles.tag} data-tone="ok">
        {t("published_tag")}
      </span>{" "}
      <b>{fill(t("published_line"), { n: draft.data?.version ?? 1 })}</b>{" "}
      <Link className={runStyles.link} href={`/reports?project=${run.project.id}`}>
        {t("view_reports")} →
      </Link>{" "}
      <Link className={runStyles.link} href={`/runs/${run.id}/audit`}>
        {t("go_audit")}
      </Link>
      {next ? (
        <>
          {" "}
          <Link className={runStyles.primary} href={`/runs/new?project_id=${next.project.id}&start=${next.period.start}&end=${next.period.end}`}>
            {fill(t("next_intake"), { period: next.period_label })} →
          </Link>
        </>
      ) : null}
    </p>
  );
}
