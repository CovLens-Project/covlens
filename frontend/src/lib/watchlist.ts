import { LABELS_KO } from "@covlens/contracts";
import { nameOr } from "./format";

const VERDICTS: Record<string, string> = LABELS_KO.verdict;
const REASONS: Record<string, string> = LABELS_KO.reason_code;

// The backend stores a proposal as "<verdict>: <CODE>, <CODE>" (or just "<verdict>"), and bundles already
// issued keep that text. Only the code tokens are replaced; any other text (older or hand-written) stays as it is.
export function watchlistReason(reason: string): string {
  const cut = reason.indexOf(": ");
  const head = cut >= 0 ? reason.slice(0, cut) : reason;
  if (!(head in VERDICTS)) return reason;
  const codes = cut >= 0 ? reason.slice(cut + 2).split(", ") : [];
  const names = codes.map((c) => nameOr(REASONS, c.trim()));
  return names.length > 0 ? `${nameOr(VERDICTS, head)}: ${names.join(" · ")}` : nameOr(VERDICTS, head);
}
