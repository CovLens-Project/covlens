import { LABELS_KO } from "@covlens/contracts";

// Single lookup for user-facing label groups; unknown codes throw so a missing
// label is never a silent blank (frontend/CLAUDE.md).
export function labelFor(group: keyof typeof LABELS_KO, code: string): string {
  const table = LABELS_KO[group] as Record<string, string>;
  const text = table[code];
  if (text === undefined) {
    throw new Error(`Unknown label code: ${group}.${code}`);
  }
  return text;
}
