import type { Flag, RuleStatus, Verdict, components } from "@covlens/contracts";
import styles from "./Badge.module.css";
import { labelFor } from "./labels";

type MappingStatus = components["schemas"]["MappingStatus"];

type Tone = "plain" | "muted" | "caution" | "breach" | "mismatch" | "decision" | "neutral";

// Verdict colors per 10 doc: normal is black/white, undeterminable is muted,
// caution and breach carry the desaturated fills.
const VERDICT_TONE: Record<Verdict, Tone> = {
  normal: "plain",
  caution: "caution",
  suspected_breach: "breach",
  undeterminable: "muted",
};

const FLAG_TONE: Record<Flag, Tone> = {
  provisional: "caution",
  pending_approval: "decision",
  human_check: "mismatch",
  unexplained: "muted",
};

type BadgeProps =
  | { verdict: Verdict; flag?: never; inTable?: boolean; onDark?: boolean }
  | { flag: Flag; verdict?: never; inTable?: never };

export function Badge(props: BadgeProps) {
  // Lookup throws on an unknown code instead of rendering an empty pill.
  if (props.verdict !== undefined) {
    const tone = VERDICT_TONE[props.verdict];
    // In a table every verdict but the tinted ones (caution, breach) is a dot plus the name (prototype table .tag).
    const dot = props.inTable === true && (tone === "muted" || tone === "plain");
    // On a dark bar (checklist result box) the pill drops its fill and takes the bar's colour.
    const dark = props.onDark === true;
    return (
      <span className={`${styles.badge} ${dark ? styles.onDark : styles[tone]} ${dot ? styles.dot : ""}`} data-verdict={props.verdict}>
        {labelFor("verdict", props.verdict)}
      </span>
    );
  }
  return (
    <span className={`${styles.badge} ${styles[FLAG_TONE[props.flag]]}`} data-flag={props.flag}>
      {labelFor("flag", props.flag)}
    </span>
  );
}

// Takes the whole flag list so no caller can render some flags and drop others.
export function FlagBadges({ flags }: { flags: readonly Flag[] }) {
  return (
    <>
      {flags.map((flag) => (
        <Badge key={flag} flag={flag} />
      ))}
    </>
  );
}

// Rule and mapping states reuse the flag badges where a flag exists (pending approval, human check)
// so the same state never has two looks; the rest get a plain pill from the label dictionary.
// `approved`: the rule has a live long-term approval record, which wins over its extraction status.
export function RuleStatusBadge({ status, approved = false }: { status: RuleStatus; approved?: boolean }) {
  if (approved) {
    return (
      <span className={`${styles.badge} ${styles.neutral}`} data-rule-status="approved">
        {labelFor("approval_scope", "long_term")}
      </span>
    );
  }
  if (status === "pending_approval") return <Badge flag="pending_approval" />;
  if (status === "needs_human") return <Badge flag="human_check" />;
  const tone: Tone = status === "run_approved" ? "caution" : "neutral";
  return (
    <span className={`${styles.badge} ${styles[tone]}`} data-rule-status={status}>
      {labelFor("rule_status", status)}
    </span>
  );
}

export function MappingStatusBadge({ status }: { status: MappingStatus }) {
  if (status === "proposed") return <Badge flag="pending_approval" />;
  const tone: Tone = status === "run_approved" ? "caution" : "neutral";
  return (
    <span className={`${styles.badge} ${styles[tone]}`} data-mapping-status={status}>
      {labelFor("mapping_status", status)}
    </span>
  );
}
