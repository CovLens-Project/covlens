import Link from "next/link";
import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";
import styles from "./Tabs.module.css";

export type Tab = {
  key: string;
  label: string;
  // Black icon square above the label (prototype .atabsq); the first tab ("overview") uses the inverted square.
  icon?: IconName;
  href?: string;
  // Small muted tail after the label (wireframe v3: "6/7", "추출 전", "4건").
  tail?: ReactNode;
  locked?: boolean;
};

// Prototype asset tabs (.ssteps.atabsq): icon squares in equal columns, the current one on a grey card with a ring;
// no step numbers and no connector because the tabs are not steps.
export function Tabs({ tabs, current, label, lockedTitle }: { tabs: readonly Tab[]; current: string; label: string; lockedTitle?: string }) {
  const first = tabs[0]?.key;
  return (
    <nav aria-label={label} className={styles.tabs}>
      {tabs.map((tab) => {
        const on = tab.key === current;
        const cls = `${styles.tab} ${on ? styles.on : ""} ${tab.locked === true ? styles.locked : ""}`;
        const body = (
          <>
            {tab.icon !== undefined ? (
              <span className={`${styles.box} ${tab.key === first ? styles.inverted : ""}`}>
                <Icon name={tab.icon} size={26} />
              </span>
            ) : null}
            <span className={styles.label} aria-disabled={tab.locked === true ? "true" : undefined}>
              {tab.label}
            </span>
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
