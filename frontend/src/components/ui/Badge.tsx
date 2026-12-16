import type { Flag, Verdict } from "@covlens/contracts";
import styles from "./Badge.module.css";
import { labelFor } from "./labels";

type Tone = "plain" | "muted" | "caution" | "breach" | "mismatch" | "decision";

// Verdict colors per 10 doc: normal is black/white, undeterminable is muted,
// caution and breach carry the desaturated fills.
const VERDICT_TONE: Record<Verdict, Tone> = {
  normal: "plain",
  caution: "caution",
  suspected_breach: "breach",
  undeterminable: "muted",
};

const FLAG_TONE: Record<Flag, Tone> = {
  mock: "caution",
  provisional: "caution",
  pending_approval: "decision",
  human_check: "mismatch",
  unexplained: "muted",
};

type BadgeProps =
  | { verdict: Verdict; flag?: never }
  | { flag: Flag; verdict?: never };

export function Badge(props: BadgeProps) {
  // Lookup throws on an unknown code instead of rendering an empty pill.
  if (props.verdict !== undefined) {
    return (
      <span className={`${styles.badge} ${styles[VERDICT_TONE[props.verdict]]}`} data-verdict={props.verdict}>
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
