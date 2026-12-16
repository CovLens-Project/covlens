"use client";

import type { components } from "@covlens/contracts";
import { labelFor } from "../../../../components/ui/labels";
import styles from "../projects.module.css";

type TranslationStatus = components["schemas"]["TranslationStatus"];

const t = (key: string) => labelFor("clause_view", key);

export const VIEWS = ["source", "ko", "both"] as const;
export type View = (typeof VIEWS)[number];
const VIEW_LABEL: Record<View, string> = { source: "view_source", ko: "view_ko", both: "view_both" };

export function parseView(raw: string | null): View {
  return VIEWS.find((v) => v === raw) ?? "both";
}

export function MachineTag() {
  return <span className={styles.muted}>[{t("machine_translation")}]</span>;
}

export type ClauseTranslation = { status: TranslationStatus; text_ko?: string | null; check_notes?: readonly string[] | null };

function Translation({ excerpt, translation: tr }: { excerpt: string; translation: ClauseTranslation }) {
  const showStatus = tr.status !== "done";
  return (
    <div data-translation-status={tr.status}>
      {tr.text_ko ? (
        <p className={styles.clauseText}>
          <MachineTag /> {tr.text_ko}
        </p>
      ) : (
        <>
          <p className={styles.clauseText}>{excerpt}</p>
          <p className={styles.muted}>{t("no_translation")}</p>
        </>
      )}
      {showStatus ? <p role="status">{labelFor("translation_status", tr.status)}</p> : null}
      {tr.status === "check_failed" && tr.check_notes && tr.check_notes.length > 0 ? (
        <ul aria-label={t("check_notes")}>
          {tr.check_notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

// Shared by the document detail and the rule evidence panel so both show the same
// source / Korean / side-by-side views with the machine-translation tag.
export function ClauseText({ view, excerpt, translation }: { view: View; excerpt: string; translation: ClauseTranslation }) {
  if (view === "source") return <p className={styles.clauseText}>{excerpt}</p>;
  if (view === "ko") return <Translation excerpt={excerpt} translation={translation} />;
  return (
    <div className={styles.cols}>
      <p className={styles.clauseText}>{excerpt}</p>
      <Translation excerpt={excerpt} translation={translation} />
    </div>
  );
}

export function ColumnHeads() {
  return (
    <div className={styles.cols}>
      <h3 className={styles.colHead}>{t("source_column")}</h3>
      <h3 className={styles.colHead}>
        {t("ko_column")} <MachineTag />
      </h3>
    </div>
  );
}

export function ViewSwitch({ view, onChange }: { view: View; onChange: (v: View) => void }) {
  return (
    <>
      <div className={styles.viewSwitch} role="group" aria-label={t("view_label")}>
        {VIEWS.map((v) => (
          <button key={v} type="button" className={`${styles.pill} ${v === view ? styles.pillActive : ""}`} aria-pressed={v === view} onClick={() => onChange(v)}>
            {t(VIEW_LABEL[v])}
          </button>
        ))}
      </div>
      {view !== "source" ? <MachineTag /> : null}
    </>
  );
}
