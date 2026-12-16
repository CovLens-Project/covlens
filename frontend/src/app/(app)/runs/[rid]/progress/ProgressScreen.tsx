"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import type { components } from "@covlens/contracts";
import { Badge } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { fill } from "../../../../../lib/format";
import styles from "../../runs.module.css";
import { PARALLEL_NODES, runRefetchInterval } from "./format";

type RunDetail = components["schemas"]["RunDetail"];
type RunStep = components["schemas"]["RunStep"];

const t = (key: string) => labelFor("run_progress", key);
const STAGES = [1, 2, 3] as const;

function nodeLabel(step: RunStep): string {
  if (step.label !== "") return step.label;
  try {
    return labelFor("run_node", step.node);
  } catch {
    return step.node;
  }
}

function NodeCard({ step }: { step: RunStep }) {
  const cls = [styles.node, step.status === "running" ? styles.nodeRunning : "", step.status === "failed" ? styles.nodeFailed : ""].join(" ");
  const { work, reuse } = step.summary ?? {};
  return (
    <li className={cls} data-node={step.node} data-status={step.status}>
      <div className={styles.nodeName}>{nodeLabel(step)}</div>
      <div className={styles.muted}>{labelFor("step_status", step.status)}</div>
      {work !== undefined && reuse !== undefined ? <div>{fill(t("work_reuse"), { work, reuse })}</div> : null}
    </li>
  );
}

function StageGroup({ stage, steps }: { stage: 1 | 2 | 3; steps: readonly RunStep[] }) {
  const parallel = steps.filter((s) => PARALLEL_NODES.includes(s.node));
  const serial = steps.filter((s) => !PARALLEL_NODES.includes(s.node));
  // The prep branches are shown between intake and resolve_rules, side by side.
  const before = serial.filter((s) => s.node === "intake");
  const after = serial.filter((s) => s.node !== "intake");
  return (
    <section className={styles.stage} aria-label={t(`stage_${stage}`)} data-stage={stage}>
      <h3>{t(`stage_${stage}`)}</h3>
      <ul className={styles.nodes} style={{ listStyle: "none", padding: 0, margin: 0 }}>
        {before.map((s) => (
          <NodeCard key={s.node} step={s} />
        ))}
      </ul>
      {parallel.length > 0 ? (
        <div className={styles.parallel} role="group" aria-label={t("parallel_note")} data-parallel="true">
          <p className={styles.muted}>{t("parallel_note")}</p>
          <ul className={styles.nodes} style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {parallel.map((s) => (
              <NodeCard key={s.node} step={s} />
            ))}
          </ul>
        </div>
      ) : null}
      <ul className={styles.nodes} style={{ listStyle: "none", padding: 0, margin: 0 }}>
        {after.map((s) => (
          <NodeCard key={s.node} step={s} />
        ))}
      </ul>
    </section>
  );
}

// Routes owned by later tasks stay as disabled links (G-06 and on), as the work order says.
function Disabled({ children }: { children: ReactNode }) {
  return (
    <span className={styles.linkOff} aria-disabled="true" title={t("soon")}>
      {children} ({t("soon")})
    </span>
  );
}

function NextAction({ run }: { run: RunDetail }) {
  switch (run.status) {
    case "waiting_review":
      return (
        <Link className={styles.link} href={`/runs/${run.id}/review`}>
          {t("next_review")}
        </Link>
      );
    case "waiting_publish":
      return <Disabled>{t("next_publish")}</Disabled>;
    case "waiting_supplement":
      return (
        <Link className={styles.link} href={`/projects/${run.project.id}/documents`}>
          {t("next_supplement")}
        </Link>
      );
    default:
      return null;
  }
}

function Body({ run }: { run: RunDetail }) {
  const stopped = run.status.startsWith("waiting_");
  return (
    <>
      <section className={styles.panel}>
        <div className={styles.head}>
          <h1 className={styles.title}>
            {run.project.name} · {run.run_no}
          </h1>
          <div className={styles.row}>
            {run.is_mock ? <Badge flag="mock" /> : null}
            <span>{labelFor("run_status", run.status)}</span>
          </div>
        </div>
        <p className={styles.muted}>
          {t("run_id")} {run.id} · {t("period")} {run.period.start} ~ {run.period.end} · {t("reference_date")} {run.reference_date} · {labelFor("run_mode", run.mode)}
        </p>
        <h2>{t("pinned_title")}</h2>
        {run.inputs.length === 0 ? (
          <p className={styles.muted}>{t("pinned_none")}</p>
        ) : (
          <div className={styles.chips}>
            {run.inputs.map((i) => (
              <span key={`${i.role}-${i.sha256}`} className={styles.chip}>
                {i.title} · {i.version_label} · {i.sha256.slice(0, 8)}
                {i.is_mock ? <> <Badge flag="mock" /></> : null}
              </span>
            ))}
          </div>
        )}
        {run.exclusions.length > 0 ? (
          <>
            <h2>{t("exclusions_title")}</h2>
            <ul className={styles.list}>
              {run.exclusions.map((x) => (
                <li key={`${x.title}-${x.version_label ?? ""}-${x.reason}`}>
                  {x.title} {x.version_label ?? ""} · {labelFor("exclusion_reason", x.reason)}
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </section>
      <section className={styles.panel}>
        <h2>{t("steps_title")}</h2>
        {STAGES.map((stage) => (
          <StageGroup key={stage} stage={stage} steps={run.steps.filter((s) => s.stage === stage)} />
        ))}
      </section>
      {stopped ? (
        <section className={styles.panel} aria-label={t("stopped_title")}>
          <h2>{t("stopped_title")}</h2>
          <p>
            {labelFor("run_status", run.status)}
            {run.current_node ? ` · ${run.current_node}` : ""}
          </p>
          <p>
            {t("next_action")}: <NextAction run={run} />
          </p>
          <p>
            <Link className={styles.link} href={`/runs/${run.id}/findings`}>
              {t("findings_link")}
            </Link>
          </p>
        </section>
      ) : null}
      {run.status === "failed" ? (
        <section className={styles.bad} role="alert" aria-label={t("failed_title")}>
          <h2>{t("failed_title")}</h2>
          {run.warnings.length === 0 ? (
            <p>{t("failed_none")}</p>
          ) : (
            <ul className={styles.list}>
              {run.warnings.map((w) => (
                <li key={w.code}>{w.message}</li>
              ))}
            </ul>
          )}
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
    </>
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
