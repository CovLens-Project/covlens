"use client";

import type { ReactNode } from "react";
import type { RunStatus, components } from "@covlens/contracts";
import { Badge, Icon, Stepper, useCrumbs, type Step } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import styles from "./runs.module.css";

type RunDetail = components["schemas"]["RunDetail"];

export type RunStepKey = "progress" | "findings" | "checklist" | "decide";

const ORDER: readonly RunStepKey[] = ["progress", "findings", "checklist", "decide"];
// Findings and the review exist only once the run has stopped somewhere (05 §2.3); before that the steps are locked.
const STILL_RUNNING: readonly RunStatus[] = ["queued", "running"];

const p = (key: string) => labelFor("run_progress", key);

// Run header shared by the progress, findings and review screens (captures 30, 33, 39):
// asset line, pinned inputs, and the four run steps.
export function RunFrame({ run, current, children }: { run: RunDetail; current: RunStepKey; children: ReactNode }) {
  useCrumbs([{ label: labelFor("nav", "quarterly_run"), href: "/runs/new" }, { label: `${run.project.name} · ${run.run_no}` }]);
  const running = STILL_RUNNING.includes(run.status);
  const at = ORDER.indexOf(current);
  const step = (key: RunStepKey, label: string, icon: Step["icon"], href: string, sub?: ReactNode): Step => {
    const i = ORDER.indexOf(key);
    const locked = running && i > 0;
    return { key, label, icon, href, sub, state: locked ? "locked" : i < at ? "done" : undefined };
  };
  const steps: Step[] = [
    step("progress", p("title"), "calendar", `/runs/${run.id}/progress`, labelFor("run_status", run.status)),
    step("findings", labelFor("findings", "title"), "table", `/runs/${run.id}/findings`),
    step("checklist", labelFor("review", "checklist_title"), "list", `/runs/${run.id}/review`),
    step("decide", labelFor("review", "decide_title"), "report", `/runs/${run.id}/review/decide`),
  ];
  return (
    <div className={styles.page}>
      <section className={styles.frame}>
        <div className={styles.frameHead}>
          <span className={styles.frameIcon}>
            <Icon name="layers" size={18} />
          </span>
          <div>
            <p className={styles.frameName}>
              {run.project.name} {run.is_mock ? <Badge flag="mock" /> : null}
            </p>
            <p className={styles.frameMeta}>
              {run.run_no} · {p("period")} {run.period.start} ~ {run.period.end} · {p("reference_date")} {run.reference_date} · {labelFor("run_mode", run.mode)}
            </p>
          </div>
        </div>
        <div className={styles.pinned}>
          <strong className={styles.pinnedTitle}>{p("pinned_title")}</strong>
          {run.inputs.length === 0 ? (
            <span className={styles.muted}>{p("pinned_none")}</span>
          ) : (
            run.inputs.map((i) => (
              <span key={`${i.role}-${i.sha256}`} className={styles.chip}>
                {i.title} · {i.version_label} · {i.sha256.slice(0, 8)}
                {i.is_mock ? <> <Badge flag="mock" /></> : null}
              </span>
            ))
          )}
        </div>
        <div className={styles.frameSteps}>
          <Stepper steps={steps} current={current} label={p("steps_title")} title={p("soon")} />
        </div>
      </section>
      {children}
    </div>
  );
}
