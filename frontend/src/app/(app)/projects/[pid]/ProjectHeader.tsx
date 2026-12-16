"use client";

import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Icon, Tabs, useCrumbs, type Tab } from "../../../../components/ui";
import { labelFor } from "../../../../components/ui/labels";
import { api } from "../../../../lib/api";
import styles from "../projects.module.css";

const t = (key: string) => labelFor("projects", key);

export function useProject(pid: string) {
  return useQuery({ queryKey: ["project", pid], queryFn: () => api.get("/v1/projects/{pid}", { params: { pid } }) });
}

// Tabs owned by later tasks (G-05 and on) stay visible but locked.
const TABS: readonly { key: string; label: string; path?: string }[] = [
  { key: "overview", label: "tab_overview", path: "" },
  { key: "documents", label: "tab_documents", path: "/documents" },
  { key: "rules", label: "tab_rules", path: "/rules" },
  { key: "actuals", label: "tab_actuals" },
  { key: "findings", label: "tab_findings" },
  { key: "history", label: "tab_history" },
];

export function ProjectFrame({ pid, active, children }: { pid: string; active: "overview" | "documents" | "rules"; children: ReactNode }) {
  const project = useProject(pid);
  const name = project.data?.name ?? "";
  useCrumbs(name === "" ? null : [{ label: labelFor("nav", "assets"), href: "/projects" }, { label: name }]);
  const tabs: Tab[] = TABS.map((tab) => ({
    key: tab.key,
    label: t(tab.label),
    href: tab.path === undefined ? undefined : `/projects/${pid}${tab.path}`,
    locked: tab.path === undefined,
  }));
  return (
    <div className={styles.page}>
      <div className={styles.assetHead}>
        <span className={styles.assetIcon}>
          <Icon name="layers" size={22} />
        </span>
        <h1 className={styles.title}>{name}</h1>
      </div>
      {project.isError ? <p role="alert" className={styles.error}>{project.error.message}</p> : null}
      <Tabs tabs={tabs} current={active} label={t("tabs_label")} lockedTitle={t("tab_soon")} />
      {children}
    </div>
  );
}
