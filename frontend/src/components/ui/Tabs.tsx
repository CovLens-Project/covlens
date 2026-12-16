import Link from "next/link";
import type { ReactNode } from "react";
import styles from "./Tabs.module.css";

export type Tab = {
  key: string;
  label: string;
  href?: string;
  // Small muted tail after the label (wireframe v3: "6/7", "추출 전", "4건").
  tail?: ReactNode;
  locked?: boolean;
};

// Wireframe v3 asset tabs: plain text tabs on a grey rule, the current one bold with a 3px ink bar.
export function Tabs({ tabs, current, label, lockedTitle }: { tabs: readonly Tab[]; current: string; label: string; lockedTitle?: string }) {
  return (
    <nav aria-label={label} className={styles.tabs}>
      {tabs.map((tab) => {
        const on = tab.key === current;
        const cls = `${styles.tab} ${on ? styles.on : ""} ${tab.locked === true ? styles.locked : ""}`;
        const body = (
          <>
            <span aria-disabled={tab.locked === true ? "true" : undefined}>{tab.label}</span>
            {tab.tail !== undefined ? <small>{tab.tail}</small> : null}
          </>
        );
        return tab.href !== undefined && tab.locked !== true ? (
          <Link key={tab.key} href={tab.href} className={cls} aria-current={on ? "page" : undefined} data-tab={tab.key}>
            {body}
          </Link>
        ) : (
          <span key={tab.key} className={cls} aria-current={on ? "page" : undefined} title={tab.locked === true ? lockedTitle : undefined} data-tab={tab.key}>
            {body}
          </span>
        );
      })}
    </nav>
  );
}
