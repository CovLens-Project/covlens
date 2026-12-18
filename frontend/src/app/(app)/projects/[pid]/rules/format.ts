import type { components } from "@covlens/contracts";
import { fill, unitName } from "../../../../../lib/format";
import { labelFor } from "../../../../../components/ui/labels";

type RuleVersionOut = components["schemas"]["RuleVersionOut"];

// "87%" and "10일" stick to their number; a symbol such as MWh keeps its space.
function withUnitSpacing(name: string): string {
  return name === "%" || /[가-힣]/.test(name) ? name : ` ${name}`;
}

// The extracted value can already carry its unit ("2%" with unit "%"); the unit is added only when it is not there yet.
function withUnit(text: string, unit: unknown): string {
  if (typeof unit !== "string") return text;
  const name = unitName(unit);
  const trimmed = text.trim();
  // A unit only reads after a number: "£xxx.xm £m" and "annual annual reports" came from wording with no figure (I-53).
  if (!/\d/.test(trimmed)) return trimmed;
  return trimmed.endsWith(name) || trimmed.endsWith(unit) ? trimmed : `${text}${withUnitSpacing(name)}`;
}

// Threshold is a free-form object in the contract; show {value, unit} compactly and fall back to key=value pairs.
export function formatThreshold(threshold: RuleVersionOut["threshold"]): string {
  const { value, upper, unit, ...rest } = threshold;
  // A date needs no unit word after it ("2019-06-30", not "2019-06-30 날짜").
  const shownUnit = unit === "date" ? undefined : unit;
  const parts: string[] = [];
  if (value !== undefined && value !== null) {
    const range = upper !== undefined && upper !== null && upper !== "" ? `${String(value)} ~ ${String(upper)}` : String(value);
    parts.push(withUnit(range, shownUnit));
  }
  // Other keys are extraction leftovers with no words of their own; only their values are shown.
  for (const v of Object.values(rest)) if (v !== null && v !== undefined && typeof v !== "object" && String(v) !== "") parts.push(String(v));
  return parts.join(", ");
}

export function authorLabel(author: string): string {
  const kind = author.split(":")[0] ?? author;
  return labelFor("rules", `author_${kind}`);
}

const COMPARATOR_LABEL: Record<string, string> = { ">=": "cmp_ge", "<=": "cmp_le", ">": "cmp_gt", "<": "cmp_lt", between: "cmp_between", by_date: "cmp_by_date" };

// "87% 이상", "10일 이하"; "==" is only the value ("2030-05-16"). A comparator the dictionary does not know shows as written.
export function formatCondition(comparator: string, threshold: string): string {
  if (comparator === "==") return threshold;
  const key = COMPARATOR_LABEL[comparator];
  return key ? fill(labelFor("rules", key), { value: threshold }) : `${comparator} ${threshold}`;
}

const COMPARATOR_NAME: Record<string, string> = { ">=": "cmp_name_ge", "<=": "cmp_name_le", ">": "cmp_name_gt", "<": "cmp_name_lt", "==": "cmp_name_eq", between: "cmp_name_between", by_date: "cmp_name_by_date" };

// The comparator on its own ("이상", "기한"); one the dictionary does not know shows as written.
export function comparatorName(comparator: string): string {
  const key = COMPARATOR_NAME[comparator];
  return key ? labelFor("rules", key) : comparator;
}
