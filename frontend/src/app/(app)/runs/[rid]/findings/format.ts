import type { Flag, Verdict, components } from "@covlens/contracts";
import { labelFor } from "../../../../../components/ui/labels";
import { fill } from "../../../../../lib/format";

type FindingRow = components["schemas"]["FindingRow"];
type Evidence = components["schemas"]["FindingDetail"]["evidence"][number];

export const VERDICT_ORDER: readonly Verdict[] = ["normal", "caution", "suspected_breach", "undeterminable"];
export const FINDING_TYPES = ["consistency", "compliance", "deviation"] as const;
// "비교 상태" filter (wireframe v3): contract-model mismatch, material actual deviation, changed since the previous run.
export const CMP_FILTERS = ["mismatch", "deviation", "changed"] as const;

export function parseCmp(raw: string | null): (typeof CMP_FILTERS)[number] | "" {
  return CMP_FILTERS.find((v) => v === raw) ?? "";
}

// Cap on per-row detail requests from the table (see FindingsScreen).
export const DETAIL_ROW_LIMIT = 50;

export const t = (key: string) => labelFor("findings", key);

export function flagsOf(row: Pick<FindingRow, "flags">): Flag[] {
  return [...new Set<Flag>(row.flags)];
}

export function parseVerdict(raw: string | null): Verdict | "" {
  return VERDICT_ORDER.find((v) => v === raw) ?? "";
}

export function parseType(raw: string | null): (typeof FINDING_TYPES)[number] | "" {
  return FINDING_TYPES.find((v) => v === raw) ?? "";
}

// Numbers come from the server as given; nothing is computed or rounded here (CLAUDE.md rule 1).
export function show(value: number | string | null | undefined): string {
  return value === null || value === undefined ? t("no_value") : String(value);
}

export function showQuantity(q: { value: number; unit: string } | null | undefined): string {
  return q ? `${q.value} ${q.unit}` : t("no_value");
}

export function consistencyLabel(result: string): string {
  const table = new Map<string, string>(Object.entries({ match: labelFor("finding_consistency", "match"), mismatch: labelFor("finding_consistency", "mismatch") }));
  return table.get(result) ?? result;
}

// A cross-reference check row (D-56) has no metric; its key carries the clause number.
export function itemTitle(row: { title: string; item_key: string }): string {
  const prefix = "xref:";
  return row.item_key.startsWith(prefix) ? fill(t("xref_title"), { clause_no: row.item_key.slice(prefix.length) }) : row.title;
}

export function describeEvidence(e: Evidence): string {
  switch (e.kind) {
    case "clause":
      return `${e.document_title} · ${e.clause_no}`;
    case "document":
      return `${e.document_title} · ${labelFor("document_role", e.role)}`;
    case "model_cell":
      return fill(t("model_cell"), { sheet: e.sheet, cell: e.cell });
    case "actual_row":
      return fill(t("actual_row"), { doc: e.document_title, row: e.row });
    case "calc":
      return `${labelFor("evidence_kind", "calc")} · ${e.formula_id}`;
  }
}

export type PrevChange = { kind: "same" } | { kind: "new" } | { kind: "changed"; from: Verdict; to: Verdict };

export function diffAgainstPrevious(row: FindingRow, previous: readonly FindingRow[]): PrevChange {
  const before = previous.find((p) => p.item_key === row.item_key);
  if (!before) return { kind: "new" };
  return before.verdict === row.verdict ? { kind: "same" } : { kind: "changed", from: before.verdict, to: row.verdict };
}
