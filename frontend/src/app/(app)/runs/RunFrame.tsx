"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";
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

// "VL-R4 · 2024/25 연간 · 기준일 2025-03-31 · 분기 마감 · rev 1 · 다음 테스트 2025-03-31" (wireframe v3 .qrun).
export function runMeta(run: RunDetail): string {
  const parts = [run.run_no, run.period_label ?? `${run.period.start} ~ ${run.period.end}`, `${p("reference_date")} ${run.reference_date}`];
  if (run.reason) parts.push(labelFor("check_reason", run.reason));
  if (run.revision != null) parts.push(fill(p("revision"), { n: run.revision }));
  parts.push(`${p("next_test")} ${run.next_test_date ?? "-"}`);
  return parts.join(" · ");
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
          <AssetThumb type={self?.profile?.asset_type} size="md" />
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
        <p className={styles.pinned}>
          <strong className={styles.pinnedTitle}>{p("pinned_title")}</strong>
          {run.inputs.length === 0 ? (
            <span className={styles.muted}>{p("pinned_none")}</span>
          ) : (
            run.inputs.map((i) => (
              <span key={`${i.role}-${i.sha256}`} className={styles.chip}>
                {labelFor("document_role", i.role)} · {i.title} · {i.version_label}
              </span>
            ))
          )}
        </p>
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
