"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import type { RunStatus, components } from "@covlens/contracts";
import { Stepper, useCrumbs, type Step } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { fill } from "../../../lib/format";
import { AssetThumb } from "../projects/AssetThumb";
import styles from "./runs.module.css";

type RunDetail = components["schemas"]["RunDetail"];

export type RunStepKey = "progress" | "findings" | "checklist" | "decide";

const ORDER: readonly RunStepKey[] = ["progress", "findings", "checklist", "decide"];
// Findings and the review exist only once the run has stopped somewhere (05 §2.3); before that the steps are locked.
const STILL_RUNNING: readonly RunStatus[] = ["queued", "running"];

const p = (key: string) => labelFor("run_progress", key);

// "2025/26 3분기 · 가용률 · 기준일 2025-12-31" (prototype .qrun); the run number sits in the breadcrumb and the first step.
export function runMeta(run: RunDetail): string {
  return [run.period_label ?? `${run.period.start} ~ ${run.period.end}`, `${p("reference_date")} ${run.reference_date}`].join(" · ");
}

function stepTails(run: RunDetail, checklist: components["schemas"]["ChecklistResponse"] | undefined) {
  const running = STILL_RUNNING.includes(run.status);
  const c = run.counts;
  const items = c.normal + c.caution + c.suspected_breach + c.undeterminable;
  const checked = checklist ? checklist.items.filter((i) => i.status !== "unchecked").length : 0;
  const checklistDone = checklist !== undefined && checklist.all_checked;
  return {
    running,
    checklistDone,
    progress: fill(p("tail_run"), { run_no: run.run_no, status: labelFor("run_status", run.status) }),
    findings: running ? p("tail_locked") : fill(p("tail_items"), { count: items }),
    checklist: running
      ? p("tail_locked")
      : checklist === undefined || checklist.total === 0
        ? p("tail_nothing")
        : fill(p("tail_checked"), { done: checked, total: checklist.total }),
    decide: run.status === "published" ? p("tail_published") : running ? p("tail_locked") : checklistDone ? "" : p("tail_after_checklist"),
  };
}

// Run header shared by the four run steps (wireframe v3 .qhead): asset picker, run line,
// pinned inputs and the step bar with each step's tail.
export function RunFrame({ run, current, children }: { run: RunDetail; current: RunStepKey; children: ReactNode }) {
  useCrumbs([{ label: labelFor("nav", "quarterly_run"), href: "/runs" }, { label: `${run.project.name} · ${run.run_no}` }]);
  const router = useRouter();
  const [inputsOpen, setInputsOpen] = useState(false);
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects", { query: { limit: 500 } }) });
  const checklist = useQuery({
    queryKey: ["checklist", run.id],
    enabled: !STILL_RUNNING.includes(run.status),
    queryFn: () => api.get("/v1/runs/{rid}/checklist", { params: { rid: run.id } }),
  });
  const list = projects.data?.items ?? [];
  const self = list.find((x) => x.id === run.project.id);
  const tails = stepTails(run, checklist.data);
  const at = ORDER.indexOf(current);
  const published = run.status === "published";
  const step = (key: RunStepKey, label: string, icon: Step["icon"], href: string): Step => {
    const i = ORDER.indexOf(key);
    const locked = (tails.running && i > 0) || (key === "decide" && !tails.checklistDone && !published);
    const done = i < at || (key === "progress" && !tails.running) || (key === "decide" && published);
    return { key, label, icon, href, sub: tails[key], state: locked ? "locked" : done ? "done" : undefined };
  };
  const steps: Step[] = [
    step("progress", p("title"), "calendar", `/runs/${run.id}/progress`),
    step("findings", labelFor("findings", "title"), "table", `/runs/${run.id}/findings`),
    step("checklist", labelFor("review", "checklist_title"), "list", `/runs/${run.id}/review`),
    step("decide", labelFor("review", "decide_title"), "report", `/runs/${run.id}/review/decide`),
  ];

  // Picking another asset opens its latest run, or the quarterly list when it has none.
  function pick(pid: string) {
    const target = list.find((x) => x.id === pid);
    router.push(target?.latest_run ? `/runs/${target.latest_run.id}/progress` : "/runs");
  }

  return (
    <div className={styles.page}>
      <section className={styles.frame}>
        <div className={styles.frameHead}>
          <AssetThumb type={self?.profile?.asset_type} size="sm" />
          <div className={styles.frameRun}>
            <select className={styles.assetPick} aria-label={p("pick_asset")} value={run.project.id} onChange={(e) => pick(e.target.value)}>
              {self ? null : <option value={run.project.id}>{run.project.name}</option>}
              {list.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </select>
            <span className={styles.frameMeta}>{runMeta(run)}</span>
          </div>
          <Link className={styles.ghost} href="/runs">
            {p("list_button")}
          </Link>
        </div>
        <details className={styles.qfix} open={inputsOpen} onToggle={(e) => setInputsOpen(e.currentTarget.open)}>
          <summary>
            <strong>{p("inputs_used")}</strong>
            <span className={styles.qfixCount}>{fill(p("inputs_count"), { count: run.inputs.length })}</span>
            <span className={styles.qfixToggle}>{inputsOpen ? p("inputs_close") : p("inputs_open")}</span>
          </summary>
          {run.inputs.length === 0 ? (
            <p className={styles.muted}>{p("pinned_none")}</p>
          ) : (
            <ul className={styles.qfixList}>
              {run.inputs.map((i) => (
                <li key={`${i.role}-${i.sha256}`}>
                  <small>{labelFor("document_role", i.role)}</small>
                  <span>
                    {i.title} · {i.version_label}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </details>
        <div className={styles.frameSteps}>
          <Stepper steps={steps} current={current} label={p("steps_title")} title={p("soon")} />
        </div>
      </section>
      {children}
    </div>
  );
}

// Grey closing bar under a step (wireframe v3 .stepnext): what comes next and one black button.
export function StepNext({ note, href, action }: { note: string; href?: string; action?: string }) {
  return (
    <div className={styles.stepNext}>
      <span>{note}</span>
      {href && action ? (
        <Link className={styles.primary} href={href}>
          {action}
        </Link>
      ) : null}
    </div>
  );
}
