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
  return trimmed.endsWith(name) || trimmed.endsWith(unit) ? trimmed : `${text}${withUnitSpacing(name)}`;
}

// Threshold is a free-form object in the contract; show {value, unit} compactly and fall back to key=value pairs.
export function formatThreshold(threshold: RuleVersionOut["threshold"]): string {
  const { value, unit, ...rest } = threshold;
  const parts: string[] = [];
  if (value !== undefined && value !== null) parts.push(withUnit(String(value), unit));
  for (const [k, v] of Object.entries(rest)) if (v !== null && v !== undefined) parts.push(`${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`);
  return parts.join(", ");
}

export function authorLabel(author: string): string {
  const kind = author.split(":")[0] ?? author;
  return labelFor("rules", `author_${kind}`);
}

const COMPARATOR_LABEL: Record<string, string> = { ">=": "cmp_ge", "<=": "cmp_le", ">": "cmp_gt", "<": "cmp_lt" };

// "87% 이상", "10일 이하"; "==" is only the value ("2030-05-16"). A comparator the dictionary does not know shows as written.
export function formatCondition(comparator: string, threshold: string): string {
  if (comparator === "==") return threshold;
  const key = COMPARATOR_LABEL[comparator];
  return key ? fill(labelFor("rules", key), { value: threshold }) : `${comparator} ${threshold}`;
}
