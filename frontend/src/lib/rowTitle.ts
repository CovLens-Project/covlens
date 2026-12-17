import { LABELS_KO } from "@covlens/contracts";
import { fill } from "./format";

const FINDINGS: Record<string, string | undefined> = LABELS_KO.findings;
const label = (key: string, values: Record<string, string>) => fill(FINDINGS[key] ?? key, values);

// Title of a verdict row on every screen (D-56). A row without a rule of its own has no metric
// name, and a sub-row carries its parent's metric name, so the key shape decides before `title`.
export function rowTitle(itemKey: string, title: string): string {
  if (itemKey.startsWith("xref:")) return label("xref_title", { clause_no: itemKey.slice("xref:".length) });
  if (itemKey.startsWith("slot:")) return label("slot_title", { slot: itemKey.slice("slot:".length) });
  const cut = itemKey.lastIndexOf("/");
  if (cut > 0) {
    const sub = itemKey.slice(cut + 1);
    const named = FINDINGS[`subitem_${sub}`];
    return named ?? label("subitem_outage", { outage_id: sub });
  }
  return title;
}
