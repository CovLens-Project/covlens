import { LABELS_KO } from "@covlens/contracts";

const CALC: Record<string, string | undefined> = LABELS_KO.calc_value;
const METRIC: Record<string, string | undefined> = LABELS_KO.metric;
const FORMULA: Record<string, string | undefined> = LABELS_KO.formula_name;
const TOKEN = /\b(?:(?:vl|at)\.[a-z_]+(?:\.[a-z_]+)?|[a-z]+(?:_[a-z0-9]+)+)\b/g;

// "vl.target_gap.gap_mwh" names its last part; "vl.target_gap" is a formula; a bare key is a value or metric.
function codeName(code: string): string | undefined {
  if (code.startsWith("vl.") || code.startsWith("at.")) {
    const parts = code.split(".");
    return parts.length > 2 ? CALC[parts[2] ?? ""] : (FORMULA[code] ?? CALC[parts[1] ?? ""]);
  }
  return CALC[code] ?? METRIC[code];
}

// Cause hypotheses must cite the calc's code words (hypothesis_code_token_retry); people read their
// Korean names. "계약 COD(contract_cod)" loses the repeat; a code the dictionary lacks stays as written.
export function readableCodes(text: string): string {
  const deduped = text.replace(/\(([a-z_.]+)\)/g, (whole: string, code: string, at: number) => {
    const name = codeName(code);
    return name && text.slice(0, at).endsWith(name) ? "" : whole;
  });
  return deduped.replace(TOKEN, (code) => codeName(code) ?? code);
}
