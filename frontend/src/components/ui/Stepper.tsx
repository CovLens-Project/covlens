import Link from "next/link";
import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";
import styles from "./Stepper.module.css";

export type Step = {
  key: string;
  label: string;
  icon: IconName;
  href?: string;
  sub?: ReactNode;
  // done: check mark and a dark connector after it; locked: greyed, not a link (10 doc "단계 표시").
  state?: "done" | "locked";
};

// Asset tabs (capture 04) and run steps (capture 39) share this look: black numbered icon
// square, current item outlined on a grey card, connector line between items.
export function Stepper({ steps, current, label, title }: { steps: readonly Step[]; current: string; label: string; title?: string }) {
  return (
    <nav aria-label={label} className={styles.stepper}>
      <ol className={styles.list}>
        {steps.map((s, i) => {
          const isCurrent = s.key === current;
          const locked = s.state === "locked";
          const cls = [styles.step, isCurrent ? styles.current : "", locked ? styles.locked : "", s.state === "done" ? styles.done : ""].join(" ");
          const body = (
            <>
              <span className={styles.box}>
                <span className={styles.num} aria-hidden="true">
                  {i + 1}
                </span>
                <Icon name={s.icon} size={20} />
                {s.state === "done" ? (
                  <span className={styles.tick} aria-hidden="true">
                    <Icon name="check" size={10} strokeWidth={3} />
                  </span>
                ) : null}
              </span>
              <span className={styles.label} aria-disabled={locked ? "true" : undefined}>
                {s.label}
              </span>
              {s.sub !== undefined ? <span className={styles.sub}>{s.sub}</span> : null}
            </>
          );
          return (
            <li key={s.key} className={cls} data-step={s.key}>
              {s.href && !locked ? (
                <Link href={s.href} className={styles.link} aria-current={isCurrent ? "page" : undefined}>
                  {body}
                </Link>
              ) : (
                <span className={styles.link} aria-disabled={locked ? "true" : undefined} aria-current={isCurrent ? "page" : undefined} title={locked ? title : undefined}>
                  {body}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
