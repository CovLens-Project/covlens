"use client";

import Link from "next/link";
import type { components } from "@covlens/contracts";
import { labelFor } from "../../../../components/ui/labels";
import { fill, formatDateTime, periodText } from "../../../../lib/format";
import { ProjectFrame, useProject } from "./ProjectHeader";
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

const periodOf = (r: RunSummary) => periodText({ period_label: r.period_label, period_start: r.period.start, period_end: r.period.end }) ?? "";

const STATE: Record<Verdict, string | undefined> = { normal: styles.stOk, caution: styles.stWarn, suspected_breach: styles.stBad, undeterminable: styles.stNone };
// Worst verdict colours the card's dot and bar (same order as the asset list's risk sort).
const worstOf = (r: RunSummary): Verdict | undefined => (["suspected_breach", "caution", "undeterminable", "normal"] as const).find((v) => r.counts[v] > 0);

function VerdictTags({ run }: { run: RunSummary }) {
  const shown = TAG_ORDER.filter((v) => run.counts[v] > 0);
  return (
    <span className={styles.ovPills}>
      {shown.length === 0 ? (
        <small>{t("no_verdict")}</small>
      ) : (
        shown.map((v) => (
          <span key={v} className={styles.tag} style={{ background: TONE[v], color: INK[v] }} data-verdict={v}>
            {fill(t("verdict_count"), { verdict: labelFor("verdict", v), count: run.counts[v] })}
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
  const project = useProject(pid);
  if (runs.isPending) return <p role="status">{t("loading")}</p>;
  if (runs.isError) return <p role="alert">{runs.error.message}</p>;
  const [latest, ...others] = runs.data.items;
  if (!latest) {
    return (
      <section className={styles.panel} aria-labelledby="ov-recent">
        <h2 id="ov-recent">{t("recent_checks")}</h2>
        <div className={styles.empty}>
          <b>{t("no_checks")}</b>
          <p>{t("no_checks_hint")}</p>
        </div>
      </section>
    );
  }
  const worst = worstOf(latest);
  const state = worst ? STATE[worst] : styles.stNone;
  const nextTest = project.data?.next_test_date;
  return (
    <section className={styles.ov} aria-labelledby="ov-recent">
      <div className={`${styles.ovHero} ${state}`} data-run={latest.run_no}>
        <div>
          <span className={styles.ovKick}>
            <i />
            <span id="ov-recent">{t("now_checking")}</span>
          </span>
          <h3>{periodOf(latest)}</h3>
          <p className={styles.ovMeta}>
            {labelFor("run_status", latest.status)} · {fill(t("received_at"), { time: formatDateTime(latest.created_at) })}
          </p>
        </div>
        <div>
          <div className={styles.ovNums}>
            {COUNT_ORDER.map((v) => (
              <div key={v} className={`${styles.ovNum} ${latest.counts[v] > 0 ? STATE[v] : ""}`}
                data-on={latest.counts[v] > 0}>
                <b>{latest.counts[v]}</b>
                <span>{labelFor("verdict", v)}</span>
              </div>
            ))}
          </div>
          <div className={styles.ovBar} aria-hidden="true">
            {COUNT_ORDER.map((v) => (
              <i key={v} className={STATE[v]} style={{ flex: latest.counts[v] }} />
            ))}
          </div>
        </div>
        <div className={styles.ovAct}>
          <Link className={`${styles.btn} ${styles.btnPrimary}`} href={`/runs/${latest.id}/findings`}>
            {t("open_findings_short")} <span aria-hidden="true">→</span>
          </Link>
          {nextTest ? <small>{fill(t("next_test_on"), { date: nextTest })}</small> : null}
        </div>
      </div>
      {others.length > 0 ? (
        <div className={styles.ovList}>
          <h4>{t("other_periods")}</h4>
          <ol>
            {others.map((r) => (
              <li key={r.id} className={`${styles.ovRow} ${(worstOf(r) ? STATE[worstOf(r) as Verdict] : styles.stNone)}`} data-run={r.run_no}>
                <i className={styles.ovDot} />
                <div>
                  <b>{periodOf(r)}</b>
                </div>
                <VerdictTags run={r} />
                <span className={styles.ovSt}>{labelFor("run_status", r.status)}</span>
                <Link className={styles.ovOpen} href={`/runs/${r.id}/progress`} aria-label={`${periodOf(r)} ${t("open_other")}`}>
                  {t("open_other")} <span aria-hidden="true">→</span>
                </Link>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </section>
  );
}
