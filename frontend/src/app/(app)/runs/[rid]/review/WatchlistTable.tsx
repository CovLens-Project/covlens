import type { components } from "@covlens/contracts";
import { Badge, Table, type Column } from "../../../../../components/ui";
import { fill, joinMeta } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import { watchlistReason } from "../../../../../lib/watchlist";
import runStyles from "../../runs.module.css";
import { t } from "./format";

type WatchlistProposal = components["schemas"]["WatchlistProposal"];

// Same row name as the verdict table: an xref or sub-row key names the row, not the metric title (D-56).
export function watchTitle(w: WatchlistProposal): string {
  if (w.title === null || w.title === undefined) return watchlistReason(w.reason);
  return w.item_key ? rowTitle(w.item_key, w.title) : w.title;
}

// Follow-up proposals the draft carries, one row each. The owner column of the team screen has no field in the
// response, so it is left out; every row is still a proposal until the reviewer turns it into a follow-up (D-60).
const COLUMNS: readonly Column<WatchlistProposal>[] = [
  { key: "task", header: t("watch_col_task"), render: (w) => <strong>{watchTitle(w)}</strong> },
  {
    key: "when",
    header: t("watch_col_when"),
    render: (w) => joinMeta([watchlistReason(w.reason), w.recheck_date ? fill(t("watch_recheck"), { date: w.recheck_date }) : null]),
  },
  { key: "verdict", header: t("watch_col_verdict"), render: (w) => (w.verdict ? <Badge verdict={w.verdict} inTable /> : "-") },
  { key: "state", header: t("watch_col_state"), render: () => t("watch_state_proposed") },
];

export function WatchlistTable({ items }: { items: readonly WatchlistProposal[] }) {
  if (items.length === 0) return null;
  return (
    <section className={runStyles.panel} aria-label={t("watch_title")} data-part="watchlist">
      <h2 className={runStyles.panelTitle}>
        {t("watch_title")} <small>{fill(t("watch_count"), { count: items.length })}</small>
      </h2>
      <Table columns={COLUMNS} rows={items} rowKey={(w) => w.finding_id} emptyText={t("watch_none")} />
    </section>
  );
}
