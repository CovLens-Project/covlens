"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { labelFor } from "../../../../components/ui/labels";
import { api } from "../../../../lib/api";
import styles from "../projects.module.css";

const t = (key: string) => labelFor("projects", key);

export function useProject(pid: string) {
  return useQuery({ queryKey: ["project", pid], queryFn: () => api.get("/v1/projects/{pid}", { params: { pid } }) });
}

// Tabs owned by later tasks (G-05 and on) stay visible but disabled, as in capture 04.
const LATER_TABS = ["tab_actuals", "tab_findings", "tab_history"] as const;

export function ProjectFrame({ pid, active, children }: { pid: string; active: "overview" | "documents" | "rules"; children: ReactNode }) {
  const project = useProject(pid);
  return (
    <div className={styles.page}>
      <h1 className={styles.title}>{project.data?.name ?? ""}</h1>
      {project.isError ? <p role="alert" className={styles.error}>{project.error.message}</p> : null}
      <nav aria-label={t("tabs_label")} className={styles.tabs}>
        <Link
          href={`/projects/${pid}`}
          className={`${styles.tab} ${active === "overview" ? styles.tabActive : ""}`}
          aria-current={active === "overview" ? "page" : undefined}
        >
          {t("tab_overview")}
        </Link>
        <Link
          href={`/projects/${pid}/documents`}
          className={`${styles.tab} ${active === "documents" ? styles.tabActive : ""}`}
          aria-current={active === "documents" ? "page" : undefined}
        >
          {t("tab_documents")}
        </Link>
        <Link
          href={`/projects/${pid}/rules`}
          className={`${styles.tab} ${active === "rules" ? styles.tabActive : ""}`}
          aria-current={active === "rules" ? "page" : undefined}
        >
          {t("tab_rules")}
        </Link>
        {LATER_TABS.map((key) => (
          <span key={key} className={`${styles.tab} ${styles.tabOff}`} aria-disabled="true" title={t("tab_soon")}>
            {t(key)}
          </span>
        ))}
      </nav>
      {children}
    </div>
  );
}
