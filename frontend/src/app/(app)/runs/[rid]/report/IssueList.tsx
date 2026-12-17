import { LABELS_KO, type components } from "@covlens/contracts";
import { fill } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import runStyles from "../../runs.module.css";
import styles from "./report.module.css";
import { issueLabel, type ValidationIssue } from "./draftIssues";

type ReportSection = components["schemas"]["ReportSection"];

// Publish-time list of what blocks the draft: where it is (paragraph, sentence), why (label) and the value that tripped it.
export function IssueList({ issues, sections }: { issues: readonly ValidationIssue[]; sections: readonly ReportSection[] }) {
  const t = LABELS_KO.review;
  return (
    <div role="alert" className={runStyles.error}>
      <strong>{fill(t.publish_issues_title, { count: issues.length })}</strong>
      <ul className={styles.issues}>
        {issues.map((i, n) => {
          const section = sections.find((s) => s.key === i.section_key);
          const sentence = i.sentence_index !== null && i.sentence_index !== undefined ? section?.sentences[i.sentence_index]?.text : undefined;
          return (
            <li key={n} data-issue={i.code}>
              {section && section.title !== section.key ? `${rowTitle(section.key, section.title)} · ` : `${LABELS_KO.report_edit.human_title} · `}
              {issueLabel(i)}
              {i.detail ? <span className={styles.detail}>{i.detail}</span> : null}
              {sentence ? <div className={runStyles.muted}>“{sentence}”</div> : null}
            </li>
          );
        })}
      </ul>
      <p className={runStyles.muted}>{t.publish_issues_fix}</p>
    </div>
  );
}
