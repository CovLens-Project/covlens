import { LABELS_KO, type Flag, type Verdict, type components } from "@covlens/contracts";
import { labelFor } from "../../../../../components/ui/labels";
import { fill, formatNumber, nameOr, unitName } from "../../../../../lib/format";

type FindingRow = components["schemas"]["FindingRow"];
type FindingDetail = components["schemas"]["FindingDetail"];
type CalcRecord = components["schemas"]["CalcRecord"];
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
  if (value === null || value === undefined) return t("no_value");
  return typeof value === "number" ? formatNumber(value) : String(value);
}

// A unit the dictionary reads in Korean sticks to its number ("152일"); a symbol keeps its space ("823,480 MWh").
export function showQuantity(q: { value: number; unit: string } | null | undefined): string {
  if (!q) return t("no_value");
  const name = unitName(q.unit);
  return `${formatNumber(q.value)}${/[가-힣]/.test(name) ? "" : " "}${name}`;
}

export function consistencyLabel(result: string): string {
  const table = new Map<string, string>(Object.entries({ match: labelFor("finding_consistency", "match"), mismatch: labelFor("finding_consistency", "mismatch") }));
  return table.get(result) ?? result;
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
      return `${labelFor("evidence_kind", "calc")} · ${nameOr(LABELS_KO.formula_name, e.formula_id)}`;
  }
}

export type PrevChange = { kind: "same" } | { kind: "new" } | { kind: "changed"; from: Verdict; to: Verdict };

export function diffAgainstPrevious(row: FindingRow, previous: readonly FindingRow[]): PrevChange {
  const before = previous.find((p) => p.item_key === row.item_key);
  if (!before) return { kind: "new" };
  return before.verdict === row.verdict ? { kind: "same" } : { kind: "changed", from: before.verdict, to: row.verdict };
}

// --- calc records of a finding (the screen reads results, it never computes them: CLAUDE.md rule 1) ---

const COD_DELAY = "at.cod_delay_days";
const COD_TERMINATION = "at.termination_right_date";
const COD_CHANGE_LIMIT = "at.cod_change_limit";
const MARGIN_TO_MIN = "vl.margin_to_min";

const calcOf = (d: Pick<FindingDetail, "calcs">, formulaId: string): CalcRecord | undefined => (d.calcs ?? []).find((c) => c.formula_id === formulaId);
const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);
const num = (v: unknown): number | undefined => (typeof v === "number" ? v : undefined);
const bool = (v: unknown): boolean | undefined => (typeof v === "boolean" ? v : undefined);

export type CodFacts = {
  contractCod?: string;
  actualCod?: string;
  delayDays?: number;
  terminationFrom?: string;
  terminationReached?: boolean;
  changeLimit?: string;
  withinLimit?: boolean;
};

// Only a finding with the COD delay record is a COD item; everything comes from the stored calc records.
export function codFacts(d: Pick<FindingDetail, "calcs">): CodFacts | null {
  const delay = calcOf(d, COD_DELAY);
  if (!delay) return null;
  const term = calcOf(d, COD_TERMINATION);
  const limit = calcOf(d, COD_CHANGE_LIMIT);
  return {
    contractCod: str(delay.input_values?.contract_cod),
    actualCod: str(delay.input_values?.actual_cod),
    delayDays: num(delay.outputs?.delay_days),
    terminationFrom: str(term?.outputs?.termination_request_from),
    terminationReached: bool(term?.outputs?.reached),
    changeLimit: str(limit?.outputs?.latest_changed_cod),
    withinLimit: bool(limit?.outputs?.within_limit),
  };
}

export function delayText(days: number | undefined): string | undefined {
  return days === undefined ? undefined : fill(t("cod_delay_days"), { days: formatNumber(days) });
}

// A COD item has no margin to spare: its compliance line is the delay the calc stored ("지연 일수 152일"),
// the same figure on the findings table, the detail and the checklist (I-49).
export function complianceGap(d: Pick<FindingDetail, "calcs" | "compliance">): string | null {
  const cod = codFacts(d);
  if (cod) {
    const delay = delayText(cod.delayDays);
    return delay ? `${t("cod_delay")} ${delay}` : null;
  }
  return d.compliance?.margin ? showQuantity(d.compliance.margin) : null;
}

// "(약 588시간)": the hours a full outage would take to use up the margin, as the margin calc stored it.
export function marginHours(d: Pick<FindingDetail, "calcs">): string | null {
  const hours = num(calcOf(d, MARGIN_TO_MIN)?.outputs?.full_outage_hours);
  return hours === undefined ? null : fill(t("margin_hours"), { hours: formatNumber(hours) });
}

// Records other than the main one and the interpretation previews, which the detail screen shows elsewhere.
export function otherCalcs(d: Pick<FindingDetail, "calcs" | "compliance" | "interpretation_results">): CalcRecord[] {
  const shown = new Set<string>();
  if (d.compliance?.calc) shown.add(JSON.stringify(d.compliance.calc));
  for (const r of d.interpretation_results ?? []) if (r.calc) shown.add(JSON.stringify(r.calc));
  return (d.calcs ?? []).filter((c) => !shown.has(JSON.stringify(c)));
}
