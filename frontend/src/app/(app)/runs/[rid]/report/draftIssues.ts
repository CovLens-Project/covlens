import { LABELS_KO } from "@covlens/contracts";
import type { components } from "@covlens/contracts";

export type ValidationIssue = components["schemas"]["ValidationIssue"];

const ISSUES = LABELS_KO.draft_issue as Record<string, string>;

// The server's English `message` is never shown (D-42); a code the dictionary lacks stays as the bare code.
export function issueLabel(issue: ValidationIssue): string {
  return ISSUES[issue.code] ?? issue.code;
}

// Issues come back from a 409 as plain JSON in `details`; keep only well-formed entries.
export function issuesFromDetails(details: Record<string, unknown> | undefined): ValidationIssue[] {
  const raw = details?.issues;
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((r: unknown) => {
    const x = r as Partial<ValidationIssue> | null;
    if (!x || typeof x.section_key !== "string" || typeof x.code !== "string") return [];
    return [{ section_key: x.section_key, code: x.code, message: x.message ?? "", detail: x.detail ?? "", sentence_index: x.sentence_index ?? null }];
  });
}

export function issuesAt(issues: readonly ValidationIssue[], sectionKey: string, sentence: number | null): ValidationIssue[] {
  return issues.filter((i) => i.section_key === sectionKey && (i.sentence_index ?? null) === sentence);
}
