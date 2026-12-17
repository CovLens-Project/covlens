"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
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
import { STAGES, elapsedSeconds, runRefetchInterval, stageStartedAt, stageState, stageEndedAt, stageTitleKey, stoppedStep, type StageState } from "./format";

type RunDetail = components["schemas"]["RunDetail"];
type FindingRow = components["schemas"]["FindingRow"];
type RunStep = components["schemas"]["RunStep"];

const t = (key: string) => labelFor("run_progress", key);
const STATE_LABEL: Record<StageState, string> = { done: "s_done", on: "s_on", fail: "s_fail", skip: "s_skip", wait: "s_wait", hold: "s_wait" };
const MARK: Record<StageState, string> = { done: "✓", on: "●", fail: "○", skip: "○", wait: "○", hold: "○" };
const NODE_STATE: Record<RunStep["status"], StageState> = { pending: "wait", running: "on", done: "done", failed: "fail", skipped: "skip", waiting: "hold" };

// Re-render once a second while something runs, so the elapsed time moves between the 2 s polls.
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [active]);
  return now;
}

function duration(sec: number): string {
  const m = Math.floor(sec / 60);
  return m > 0 ? fill(t("t_min_sec"), { m, s: sec % 60 }) : fill(t("t_sec"), { s: sec });
}

function Mark({ state }: { state: StageState }) {
  return state === "on" ? <span className={styles.spin} aria-hidden="true" /> : <>{MARK[state]}</>;
}

// The running stage's log line: what it is doing, how long it has run, and each of its nodes. Only real step
// states and times are shown; there is no percentage because the graph does not report one.
function LiveRow({ title, stageKey, nodes, steps, now }: { title: string; stageKey: string; nodes: readonly string[]; steps: readonly RunStep[]; now: number }) {
  const started = stageStartedAt(steps, nodes);
  const own = steps.filter((s) => nodes.includes(s.node));
  return (
    <li className={styles.live} data-live={stageKey}>
      <span className={styles.spin} aria-hidden="true" /> <span>{fill(t("log_state"), { stage: title, state: t("s_on") })}</span>
      {started ? <small className={styles.elapsed}>{fill(t("elapsed"), { time: duration(elapsedSeconds(started, now)) })}</small> : null}
      <span className={styles.liveBar} aria-hidden="true" />
      <p className={styles.doing}>{t(`doing_${stageKey}`)}</p>
      {own.length > 1 ? (
        <ul className={styles.nodes}>
          {own.map((s) => (
            <li key={s.node} data-node={s.node} data-state={NODE_STATE[s.status]}>
              <Mark state={NODE_STATE[s.status]} /> {fill(t("node_state"), { node: labelFor("run_node", s.node), state: t(STATE_LABEL[NODE_STATE[s.status]]) })}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  );
}

// Six stage tiles and their log (wireframe v3 SC-08): only stages the run has really reached, no fake percentage.
function Stages({ run }: { run: RunDetail }) {
  const rows = STAGES.map((s) => ({ ...s, state: stageState(run.steps, s.nodes), at: stageEndedAt(run.steps, s.nodes), title: t(stageTitleKey(s, run.steps)) }));
  const now = useNow(rows.some((r) => r.state === "on"));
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
            <Mark state={s.state} /> {s.title}
            <small>{t(STATE_LABEL[s.state])}</small>
            {s.state === "on" ? <span className={styles.liveBar} aria-hidden="true" /> : null}
          </li>
        ))}
      </ol>
      <h2 className={styles.asub}>{t("log_title")}</h2>
      <ul className={styles.ikman} aria-label={t("log_title")}>
        {rows.map((s) =>
          s.state === "done" && s.at ? (
            <li key={s.key}>{fill(t("log_done"), { stage: s.title, at: formatDateTime(s.at) })}</li>
          ) : s.state === "on" ? (
            <LiveRow key={s.key} title={s.title} stageKey={s.key} nodes={s.nodes} steps={run.steps} now={now} />
          ) : s.state === "fail" || s.state === "hold" ? (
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
