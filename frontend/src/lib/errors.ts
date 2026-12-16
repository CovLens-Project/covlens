import { LABELS_KO } from "@covlens/contracts";
import { ApiError } from "./api";
import { fill } from "./format";

const CODES = LABELS_KO.api_error as Record<string, string>;
const REASONS = LABELS_KO.invalid_decision_reason as Record<string, string>;

// D-41: the server's English message never reaches the screen; the code picks the Korean line.
export function errorText(err: unknown, fallback: string): string {
  if (!(err instanceof ApiError)) return fallback;
  if (err.code === "INVALID_DECISION") {
    const index = err.details?.index;
    const reason = err.details?.reason;
    if (typeof index === "number") {
      const why = typeof reason === "string" ? (REASONS[reason] ?? LABELS_KO.review.invalid_decision_unknown) : LABELS_KO.review.invalid_decision_unknown;
      return fill(LABELS_KO.review.invalid_decision, { n: index + 1, reason: why });
    }
  }
  return CODES[err.code] ?? fallback;
}
