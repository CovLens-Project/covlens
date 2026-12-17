"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { LABELS_KO, type components } from "@covlens/contracts";
import { Badge, FlagBadges } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { fill, formatDateTime, nameOr, periodText } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import { RetryRun } from "../../RetryRun";
import { RunFrame, StepNext } from "../../RunFrame";
import styles from "../../runs.module.css";
import { STAGES, runRefetchInterval, stageState, stageEndedAt, stageTitleKey, stoppedStep, type StageState } from "./format";

type RunDetail = components["schemas"]["RunDetail"];
type FindingRow = components["schemas"]["FindingRow"];

const t = (key: string) => labelFor("run_progress", key);
const STATE_LABEL: Record<StageState, string> = { done: "s_done", on: "s_on", fail: "s_fail", skip: "s_skip", wait: "s_wait", hold: "s_wait" };
const MARK: Record<StageState, string> = { done: "✓", on: "●", fail: "○", skip: "○", wait: "○", hold: "○" };

// Six stage tiles and their log (wireframe v3 SC-08): only stages the run has really reached, no fake percentage.
function Stages({ run }: { run: RunDetail }) {
  const rows = STAGES.map((s) => ({ ...s, state: stageState(run.steps, s.nodes), at: stageEndedAt(run.steps, s.nodes), title: t(stageTitleKey(s, run.steps)) }));
  return (
    <section className={styles.panel} aria-label={t("steps_title")}>
      <div className={styles.panelHead}>
        <h1>{t("steps_title")}</h1>
        <Link className={styles.ghost} href={`/projects/${run.project.id}/history`}>
          {t("go_history")}
        </Link>
      </div>
      <ol className={styles.run6}>
        {rows.map((s) => (
          <li key={s.key} data-stage={s.key} data-state={s.state}>
            {MARK[s.state]} {s.title}
            <small>{t(STATE_LABEL[s.state])}</small>
          </li>
        ))}
      </ol>
      <h2 className={styles.asub}>{t("log_title")}</h2>
      <ul className={styles.ikman} aria-label={t("log_title")}>
        {rows.map((s) =>
          s.state === "done" && s.at ? (
            <li key={s.key}>{fill(t("log_done"), { stage: s.title, at: formatDateTime(s.at) })}</li>
          ) : s.state === "on" || s.state === "fail" || s.state === "hold" ? (
            <li key={s.key}>{fill(t("log_state"), { stage: s.title, state: t(STATE_LABEL[s.state]) })}</li>
          ) : null,
        )}
      </ul>
    </section>
  );
}

// What the agent did, built from the run and its findings; nothing here is made up on the screen.
function Activity({ run, findings }: { run: RunDetail; findings: readonly FindingRow[] }) {
  const done = (node: string) => run.steps.some((s) => s.node === node && s.status === "done");
  const skipped = (node: string) => run.steps.some((s) => s.node === node && s.status === "skipped");
  const c = run.counts;
  const flagged = c.caution + c.suspected_breach + c.undeterminable;
  const head = [t("act_intake"), periodText({ period_label: run.period_label, period_start: run.period.start, period_end: run.period.end }), run.reason ? labelFor("check_reason", run.reason) : null].filter(Boolean).join(" · ");
  return (
    <section className={styles.panel} aria-label={t("activity_title")}>
      <h2 className={styles.panelTitle}>{t("activity_title")}</h2>
      <ul className={styles.ikman}>
        <li>{head}</li>
        {done("intake") ? <li>{fill(t("act_inputs"), { count: run.inputs.length })}</li> : null}
        {done("resolve_rules") ? <li>{t("act_rules")}</li> : null}
        {done("compare")
          ? findings.map((f) => (
              <li key={f.id} data-finding={f.item_key}>
                {rowTitle(f.item_key, f.title)} → <Badge verdict={f.verdict} />
                <FlagBadges flags={f.flags} />
              </li>
            ))
          : null}
        {done("compare") ? <li>{fill(t("act_flagged"), { count: flagged })}</li> : null}
        {done("explain") && flagged > 0 ? <li>{t("act_cause")}</li> : null}
        {skipped("explain") || (done("compare") && flagged === 0 && !done("explain")) ? <li>{t("act_no_cause")}</li> : null}
        {done("draft") ? <li>{t("act_draft")}</li> : null}
      </ul>
    </section>
  );
}

function Next({ run }: { run: RunDetail }) {
  if (run.status === "queued" || run.status === "running" || run.status === "failed") return null;
  if (run.status === "waiting_supplement")
    return <StepNext note={t("supplement_note")} href={`/projects/${run.project.id}/documents`} action={t("next_supplement")} />;
  const note = run.status === "waiting_review" ? t("waiting_review_note") : run.status === "waiting_publish" ? t("waiting_publish_note") : t("done_note");
  return <StepNext note={note} href={`/runs/${run.id}/findings`} action={t("go_findings")} />;
}

function Body({ run }: { run: RunDetail }) {
  const compared = run.steps.some((s) => s.node === "compare" && s.status === "done");
  const findings = useQuery({
    queryKey: ["findings", run.id, "", "", ""],
    enabled: compared,
    queryFn: () => api.get("/v1/runs/{rid}/findings", { params: { rid: run.id } }),
  });
  const stoppedAt = stoppedStep(run.steps);
  return (
    <RunFrame run={run} current="progress">
      {run.status === "failed" ? (
        <section className={styles.bad} role="alert" aria-label={t("failed_title")}>
          <h2>{t("failed_title")}</h2>
          {run.warnings.length === 0 ? (
            <p>{stoppedAt ? fill(t("failed_at_step"), { step: nameOr(LABELS_KO.run_node, stoppedAt.node) }) : t("failed_none")}</p>
          ) : (
            <ul className={styles.list}>
              {run.warnings.map((w) => (
                <li key={w.code}>{w.message}</li>
              ))}
            </ul>
          )}
          <RetryRun rid={run.id} />
        </section>
      ) : null}
      <Stages run={run} />
      <Activity run={run} findings={findings.data?.items ?? []} />
      {run.exclusions.length > 0 ? (
        <section className={styles.panel} aria-label={t("exclusions_title")}>
          <h2 className={styles.panelTitle}>{t("exclusions_title")}</h2>
          <ul className={styles.ikman}>
            {run.exclusions.map((x) => (
              <li key={`${x.title}-${x.version_label ?? ""}-${x.reason}`}>
                {x.title} {x.version_label ?? ""} · {labelFor("exclusion_reason", x.reason)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {run.warnings.length > 0 && run.status !== "failed" ? (
        <section className={styles.notice}>
          <h2>{t("warnings_title")}</h2>
          <ul className={styles.list}>
            {run.warnings.map((w) => (
              <li key={w.code}>{w.message}</li>
            ))}
          </ul>
        </section>
      ) : null}
      <Next run={run} />
    </RunFrame>
  );
}

export function ProgressScreen({ rid }: { rid: string }) {
  const q = useQuery({
    queryKey: ["run", rid],
    queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }),
    refetchInterval: (query) => runRefetchInterval(query.state.data?.status),
  });
  return (
    <div className={styles.page}>
      {q.isPending ? <p role="status">{t("loading")}</p> : null}
      {q.isError ? (
        <p role="alert" className={styles.error}>
          {q.error instanceof ApiError ? q.error.message : labelFor("projects", "load_error")}
        </p>
      ) : null}
      {q.data ? <Body run={q.data} /> : null}
    </div>
  );
}
