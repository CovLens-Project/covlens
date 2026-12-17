import type { components } from "@covlens/contracts";
import { unitName } from "../../../../../lib/format";
import { labelFor } from "../../../../../components/ui/labels";

type RuleVersionOut = components["schemas"]["RuleVersionOut"];

// Threshold is a free-form object in the contract; show {value, unit} compactly and fall back to key=value pairs.
export function formatThreshold(threshold: RuleVersionOut["threshold"]): string {
  const { value, unit, ...rest } = threshold;
  const parts: string[] = [];
  if (value !== undefined && value !== null) parts.push(`${String(value)}${typeof unit === "string" ? ` ${unitName(unit)}` : ""}`);
  for (const [k, v] of Object.entries(rest)) if (v !== null && v !== undefined) parts.push(`${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`);
  return parts.join(", ");
}

export function authorLabel(author: string): string {
  const kind = author.split(":")[0] ?? author;
  return labelFor("rules", `author_${kind}`);
}
