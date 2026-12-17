"use client";

import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import type { components } from "@covlens/contracts";
import { Icon, Tabs, useCrumbs, type IconName, type Tab } from "../../../../components/ui";
import { labelFor } from "../../../../components/ui/labels";
import { api } from "../../../../lib/api";
import { fill, formatShortDateTime } from "../../../../lib/format";
import { AssetForm } from "../AssetForm";
import { AssetThumb } from "../AssetThumb";
import styles from "../projects.module.css";
import tabStyles from "./assetTabs.module.css";
import Link from "next/link";

const t = (key: string) => labelFor("projects", key);

export function useProject(pid: string) {
  return useQuery({ queryKey: ["project", pid], queryFn: () => api.get("/v1/projects/{pid}", { params: { pid } }) });
}

type TabKey = "overview" | "documents" | "rules" | "actuals" | "results" | "history";
type ProjectDetail = components["schemas"]["ProjectDetail"];

const TABS: readonly { key: TabKey; label: string; path: string; icon: IconName }[] = [
  { key: "overview", label: "tab_overview", path: "", icon: "pulse" },
  { key: "documents", label: "tab_documents", path: "/documents", icon: "file" },
  { key: "rules", label: "tab_rules", path: "/rules", icon: "arrows" },
  { key: "actuals", label: "tab_actuals", path: "/actuals", icon: "bars" },
  { key: "results", label: "tab_findings", path: "/results", icon: "checkCircle" },
  { key: "history", label: "tab_history", path: "/history", icon: "clock" },
];

// Wireframe v3 tab tails: documents ready/total, rule approval progress, actuals and run counts.
function tailOf(key: TabKey, p: ProjectDetail | undefined): string | undefined {
  if (!p) return undefined;
  switch (key) {
    case "documents":
      return p.documents_ready === null || p.documents_ready === undefined ? undefined : fill(t("tail_documents"), { ready: p.documents_ready, total: p.document_count });
    case "rules": {
      const r = p.rules_summary;
      if (!r) return undefined;
      if (!r.extracted) return t("tail_rules_none");
      return r.mappings_total > 0
        ? fill(t("tail_rules_mappings"), { approved: r.rules_approved, total: r.rules_total, mapped: r.mappings_approved, mtotal: r.mappings_total })
        : fill(t("tail_rules"), { approved: r.rules_approved, total: r.rules_total });
    }
    case "actuals":
      return p.actuals_count === null || p.actuals_count === undefined ? undefined : fill(t("tail_actuals"), { count: p.actuals_count });
    case "results":
      return p.latest_run?.created_at ? fill(t("tail_results"), { time: formatShortDateTime(p.latest_run.created_at) }) : undefined;
    case "history":
      return p.run_count ? fill(t("tail_history"), { count: p.run_count }) : undefined;
    default:
      return undefined;
  }
}

// Team screen's grey strip under the tabs: shown on every tab while a person still has review items to open.
function ReviewBand({ project }: { project: ProjectDetail | undefined }) {
  const pending = project?.review_pending ?? 0;
  const run = project?.latest_run;
  const tally = run?.review_tally;
  const open = tally ? tally.decisions + tally.checklist_unchecked : pending;
  // Requests left open on a run that already went past review are history, not work.
  if (!project || open <= 0 || !run || run.status !== "waiting_review") return null;
  return (
    <div className={tabStyles.reviewBand} role="status">
      <p>
        <b>{t("review_band_title")}</b> · {tally ? fill(t("review_band_tally"), { decisions: tally.decisions, unchecked: tally.checklist_unchecked }) : fill(t("review_band_text"), { count: pending })}
      </p>
      <Link className={`${tabStyles.btn} ${tabStyles.btnPrimary}`} href={`/runs/${run.id}/review`}>
        {t("open_first_review")} <span aria-hidden="true">→</span>
      </Link>
    </div>
  );
}

export function ProjectFrame({ pid, active, children }: { pid: string; active: TabKey; children: ReactNode }) {
  const project = useProject(pid);
  const [editing, setEditing] = useState(false);
  const name = project.data?.name ?? "";
  useCrumbs(name === "" ? null : [{ label: labelFor("nav", "assets"), href: "/projects" }, { label: name }]);
  const tabs: Tab[] = TABS.map((tab) => ({
    key: tab.key,
    label: t(tab.label),
    icon: tab.icon,
    href: `/projects/${pid}${tab.path}`,
    tail: tailOf(tab.key, project.data),
  }));
  return (
    <div className={styles.page}>
      <div className={styles.assetHeadRow}>
        <div className={styles.assetHead}>
          <AssetThumb type={project.data?.profile?.asset_type} size="md" />
          <h1 className={styles.title}>{name}</h1>
        </div>
        <button type="button" className={styles.cta} onClick={() => setEditing(true)} disabled={!project.data}>
          <Icon name="gear" size={16} /> {t("settings")}
        </button>
      </div>
      {project.isError ? <p role="alert" className={styles.error}>{project.error.message}</p> : null}
      <Tabs tabs={tabs} current={active} label={t("tabs_label")} />
      <ReviewBand project={project.data} />
      {children}
      {editing && project.data ? <AssetForm project={project.data} onClose={() => setEditing(false)} /> : null}
    </div>
  );
}
