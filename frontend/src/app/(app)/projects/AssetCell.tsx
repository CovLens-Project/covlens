import Link from "next/link";
import type { components } from "@covlens/contracts";
import { labelFor } from "../../../components/ui/labels";
import { formatCapacity } from "../../../lib/format";
import { AssetThumb } from "./AssetThumb";
import styles from "./AssetCell.module.css";

type ProjectSummary = components["schemas"]["ProjectSummary"];
type RunCounts = components["schemas"]["RunCounts"];

// Wireframe v3 asset cell: glyph + bold name, then "code · type · capacity" in small grey.
export function AssetCell({ project }: { project: ProjectSummary }) {
  const p = project.profile;
  const line = [project.code, p ? labelFor("asset_type", p.asset_type) : null, p ? formatCapacity(p.capacity) : null].filter(Boolean).join(" · ");
  return (
    <div className={styles.cell}>
      <div className={styles.name}>
        <AssetThumb type={p?.asset_type} />
        <Link className={styles.link} href={`/projects/${project.id}`}>
          {project.name}
        </Link>
      </div>
      <small className={styles.sub}>{line}</small>
    </div>
  );
}

const ORDER = ["suspected_breach", "caution", "undeterminable", "normal"] as const;
const TONE: Record<(typeof ORDER)[number], string | undefined> = { suspected_breach: styles.bad, caution: styles.warn, undeterminable: styles.none, normal: styles.ok };

// "정상 1" style summary of the latest run: one tag per verdict that occurred, with its count.
export function VerdictSummary({ counts }: { counts: RunCounts | null | undefined }) {
  // A run whose counts are null (none produced yet) is "-"; no run at all, or all-zero counts, read "no verdict".
  if (counts === null) return <span className={styles.sub}>{labelFor("projects", "none")}</span>;
  const shown = counts ? ORDER.filter((v) => counts[v] > 0) : [];
  if (!counts || shown.length === 0) return <span className={styles.sub}>{labelFor("projects", "no_verdict")}</span>;
  return (
    <span className={styles.verdicts}>
      {shown.map((v) => (
        <span key={v} className={styles.vitem} data-verdict-count={v}>
          <span className={`${styles.tag} ${TONE[v]}`}>{labelFor("verdict", v)}</span>
          <small>{counts[v]}</small>
        </span>
      ))}
    </span>
  );
}

// Worst verdict of the latest run as an index into ORDER (0 = suspected breach); no run sorts last.
export function riskRank(counts: RunCounts | null | undefined): number {
  if (!counts) return ORDER.length;
  const worst = ORDER.findIndex((v) => counts[v] > 0);
  return worst === -1 ? ORDER.length : worst;
}

export function ReadinessTag({ readiness }: { readiness: ProjectSummary["readiness"] }) {
  if (!readiness) return <span className={styles.sub}>{labelFor("projects", "none")}</span>;
  return <span className={`${styles.tag} ${readiness === "ready" ? styles.ok : styles.warn}`}>{labelFor("readiness", readiness)}</span>;
}
