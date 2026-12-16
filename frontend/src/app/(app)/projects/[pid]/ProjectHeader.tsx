"use client";

import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Icon, Stepper, useCrumbs, type IconName, type Step } from "../../../../components/ui";
import { labelFor } from "../../../../components/ui/labels";
import { api } from "../../../../lib/api";
import styles from "../projects.module.css";

const t = (key: string) => labelFor("projects", key);

export function useProject(pid: string) {
  return useQuery({ queryKey: ["project", pid], queryFn: () => api.get("/v1/projects/{pid}", { params: { pid } }) });
}

// Tabs owned by later tasks (G-05 and on) stay visible but locked, as in capture 04.
const TABS: readonly { key: string; label: string; icon: IconName; path?: string }[] = [
  { key: "overview", label: "tab_overview", icon: "grid", path: "" },
  { key: "documents", label: "tab_documents", icon: "file", path: "/documents" },
  { key: "rules", label: "tab_rules", icon: "arrows", path: "/rules" },
  { key: "actuals", label: "tab_actuals", icon: "bars" },
  { key: "findings", label: "tab_findings", icon: "checkCircle" },
  { key: "history", label: "tab_history", icon: "clock" },
];

export function ProjectFrame({ pid, active, children }: { pid: string; active: "overview" | "documents" | "rules"; children: ReactNode }) {
  const project = useProject(pid);
  const name = project.data?.name ?? "";
  useCrumbs(name === "" ? null : [{ label: labelFor("nav", "assets"), href: "/projects" }, { label: name }]);
  const steps: Step[] = TABS.map((tab) => ({
    key: tab.key,
    label: t(tab.label),
    icon: tab.icon,
    href: tab.path === undefined ? undefined : `/projects/${pid}${tab.path}`,
    state: tab.path === undefined ? "locked" : undefined,
  }));
  return (
    <div className={styles.page}>
      <div className={styles.assetHead}>
        <span className={styles.assetIcon}>
          <Icon name="layers" size={20} />
        </span>
        <h1 className={styles.title}>{name}</h1>
      </div>
      {project.isError ? <p role="alert" className={styles.error}>{project.error.message}</p> : null}
      <div className={styles.tabs}>
        <Stepper steps={steps} current={active} label={t("tabs_label")} title={t("tab_soon")} />
      </div>
      {children}
    </div>
  );
}
