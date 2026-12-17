import { LABELS_KO } from "@covlens/contracts";
import { fill, metricName } from "./format";

const FINDINGS: Record<string, string | undefined> = LABELS_KO.findings;
const CLAUSE_TYPES: Record<string, string | undefined> = LABELS_KO.clause_type;
const SLOT_NAMES: Record<string, string | undefined> = LABELS_KO.slot_name;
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
  return isCode(title) ? codeName(title) : title;
}

// A title that is a stored key (no spaces, ASCII only, e.g. "change_in_law::none" from an older run), not a name.
const isCode = (text: string) => /^[a-z][a-z0-9_]*[_:.][\w:.()/-]*$/i.test(text);

// The key's first part names the clause type, slot or metric; a key the dictionary does not know gets a plain sentence.
function codeName(code: string): string {
  const head = code.split(/[:/]/)[0] ?? code;
  return CLAUSE_TYPES[head] ?? SLOT_NAMES[head] ?? (head in LABELS_KO.metric ? metricName(head) : label("title_unnamed", {}));
}
