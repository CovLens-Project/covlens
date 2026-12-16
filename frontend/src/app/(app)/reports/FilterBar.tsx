"use client";

import type { ReactNode } from "react";
import styles from "./reports.module.css";

export type Chip = { value: string; label: string; icon?: ReactNode };

// Wireframe v3 .fbar: a label column and rows of pill buttons; one pill is pressed per row.
export function FilterBar({ children }: { children: ReactNode }) {
  return <div className={styles.fbar}>{children}</div>;
}

export function ChipRow({ label, chips, value, onChange }: { label: string; chips: readonly Chip[]; value: string; onChange: (v: string) => void }) {
  return (
    <>
      <span>{label}</span>
      <div className={styles.fchips} role="group" aria-label={label}>
        {chips.map((c) => (
          <button key={c.value} type="button" className={styles.fchip} aria-pressed={c.value === value} onClick={() => onChange(c.value)}>
            {c.icon}
            {c.label}
          </button>
        ))}
      </div>
    </>
  );
}
