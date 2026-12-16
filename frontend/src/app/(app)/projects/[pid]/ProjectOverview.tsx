"use client";

import Link from "next/link";
import type { components } from "@covlens/contracts";
import { Table, type Column } from "../../../../components/ui";
import { labelFor } from "../../../../components/ui/labels";
import { fill } from "../../../../lib/format";
import { ProjectFrame } from "./ProjectHeader";
import { useAssetRuns } from "./useAssetRuns";
import styles from "./assetTabs.module.css";

type RunSummary = components["schemas"]["RunSummary"];
type Verdict = "normal" | "caution" | "suspected_breach" | "undeterminable";

const t = (key: string) => labelFor("projects", key);
// Wireframe order for the tags of one check: worst first.
const TAG_ORDER: readonly Verdict[] = ["undeterminable", "suspected_breach", "caution", "normal"];
const COUNT_ORDER: readonly Verdict[] = ["normal", "caution", "suspected_breach", "undeterminable"];
const TONE: Record<Verdict, string> = { normal: "var(--ok-bg)", caution: "var(--caution-bg)", suspected_breach: "var(--breach-bg)", undeterminable: "var(--none-bg)" };
const INK: Record<Verdict, string> = { normal: "var(--ok-fg)", caution: "var(--caution-fg)", suspected_breach: "var(--breach-fg)", undeterminable: "var(--none-fg)" };

const periodOf = (r: RunSummary) => r.period_label ?? `${r.period.start} ~ ${r.period.end}`;

function VerdictTags({ run }: { run: RunSummary }) {
  const shown = TAG_ORDER.filter((v) => run.counts[v] > 0);
  return (
    <span className={styles.tags}>
      {shown.length === 0 ? (
        <span className={styles.tag}>{t("no_verdict")}</span>
      ) : (
        shown.map((v) => (
          <span key={v} className={styles.tag} style={{ background: TONE[v], color: INK[v] }} data-verdict={v}>
            {labelFor("verdict", v)}
          </span>
        ))
      )}
    </span>
  );
}

export function ProjectOverview({ pid }: { pid: string }) {
  return (
    <ProjectFrame pid={pid} active="overview">
      <Overview pid={pid} />
    </ProjectFrame>
  );
}

function Overview({ pid }: { pid: string }) {
  const runs = useAssetRuns(pid);
  if (runs.isPending) return <p role="status">{t("loading")}</p>;
  if (runs.isError) return <p role="alert">{runs.error.message}</p>;
  const items = runs.data.items;
  // One row per period: the newest run of that period stands for it.
  const byPeriod = new Map<string, RunSummary>();
  for (const r of items) if (!byPeriod.has(periodOf(r))) byPeriod.set(periodOf(r), r);
  const columns: readonly Column<RunSummary>[] = [
    { key: "period", header: t("col_period"), render: (r) => <span className={styles.strong}>{periodOf(r)}</span> },
    ...COUNT_ORDER.map((v) => ({ key: v, header: labelFor("verdict", v), render: (r: RunSummary) => (r.counts[v] > 0 ? r.counts[v] : "-") })),
    {
      key: "go",
      header: "",
      render: () => (
        <Link className={`${styles.btn} ${styles.btnSmall}`} href={`/projects/${pid}/history`}>
          {t("to_history")} <span aria-hidden="true">→</span>
        </Link>
      ),
    },
  ];
  return (
    <>
      <section className={styles.panel} aria-labelledby="ov-recent">
        <h2 id="ov-recent">
          {t("recent_checks")} <small>{fill(t("recent_checks_count"), { count: items.length })}</small>
        </h2>
        {items.length === 0 ? (
          <div className={styles.empty}>
            <b>{t("no_checks")}</b>
            <p>{t("no_checks_hint")}</p>
          </div>
        ) : (
          <div className={styles.rcards}>
            {items.map((r) => (
              <div key={r.id} className={styles.rcard} data-run={r.run_no}>
                <div className={styles.rmain}>
                  <VerdictTags run={r} />
                  <span>
                    {periodOf(r)} · <Link href={`/runs/${r.id}/progress`}>{r.run_no}</Link> · {labelFor("run_status", r.status)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
      {items.length > 0 ? (
        <section className={styles.panel} aria-labelledby="ov-summary">
          <h2 id="ov-summary">{t("period_summary")}</h2>
          <Table columns={columns} rows={[...byPeriod.values()]} rowKey={(r) => r.id} emptyText={t("no_checks")} />
        </section>
      ) : null}
    </>
  );
}
