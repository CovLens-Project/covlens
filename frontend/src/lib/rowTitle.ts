import { LABELS_KO } from "@covlens/contracts";
import { fill, metricName, slotName } from "./format";

const FINDINGS: Record<string, string | undefined> = LABELS_KO.findings;
const label = (key: string, values: Record<string, string>) => fill(FINDINGS[key] ?? key, values);

// Title of a verdict row on every screen (D-56). A row without a rule of its own has no metric
// name, and a sub-row carries its parent's metric name, so the key shape decides before `title`.
export function rowTitle(itemKey: string, title: string): string {
  if (itemKey.startsWith("xref:")) return label("xref_title", { clause_no: itemKey.slice("xref:".length) });
  if (itemKey.startsWith("slot:")) return label("slot_title", { slot: slotName(itemKey.slice("slot:".length)) });
  const cut = itemKey.lastIndexOf("/");
  if (cut > 0) {
    const sub = itemKey.slice(cut + 1);
    const named = FINDINGS[`subitem_${sub}`];
    return named ?? label("subitem_outage", { outage_id: sub });
  }
  // The server falls back to the key itself when the rule has no metric name (change_in_law::none);
  // an older run may have stored any key as the title.
  if (title === itemKey || isCode(title)) return keyTitle(title);
  return title;
}

// A title that is a stored key (no spaces, ASCII only), not a name.
const isCode = (text: string) => /^[a-z][a-z0-9_]*[_:.][\w:.()/-]*$/i.test(text);

// "{slot}:{metric}:{formula}" as "치유 기간 · 해지 요청 가능일"; the formula part is not a name.
function keyTitle(itemKey: string): string {
  const [slot = itemKey, metric = ""] = itemKey.split(":");
  return metric ? `${slotName(slot)} · ${metricName(metric)}` : slotName(slot);
}
