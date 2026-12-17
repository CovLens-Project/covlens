import { labelFor } from "../../../../../components/ui/labels";
import { fill, isKeyText, unitName } from "../../../../../lib/format";

const m = (key: string) => labelFor("mappings", key);

// key=value pairs after the code ("expected=percent,found=ratio,scale_100x").
function pairs(rest: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const part of rest.split(",")) {
    const eq = part.indexOf("=");
    out[eq < 0 ? part : part.slice(0, eq)] = eq < 0 ? "" : part.slice(eq + 1);
  }
  return out;
}

function noteLine(note: string): string {
  const cut = note.indexOf(":");
  const code = cut < 0 ? note : note.slice(0, cut);
  const rest = cut < 0 ? "" : note.slice(cut + 1);
  switch (code) {
    case "unit_match":
      return fill(m("note_unit_match"), { unit: unitName(rest) });
    case "unverifiable":
      return m(rest === "conflicting_reference_units" ? "note_units_conflict" : "note_unit_unknown");
    case "unit_mismatch": {
      const p = pairs(rest);
      const text = fill(m("note_unit_mismatch"), { expected: unitName(p.expected ?? ""), found: unitName(p.found ?? "") });
      return "scale_100x" in p ? `${text} · ${m("note_scale_100x")}` : text;
    }
    case "unit_mismatch_in_reference": {
      const eq = rest.lastIndexOf("=");
      return fill(m("note_ref_unit_mismatch"), { cell: eq < 0 ? rest : rest.slice(0, eq), unit: unitName(eq < 0 ? "" : rest.slice(eq + 1)) });
    }
    case "period_axis_mismatch": {
      const p = pairs(rest);
      return fill(m("note_period_axis"), { target: p.target ?? "", source: p.source ?? "" });
    }
    default:
      return isKeyText(note) ? m("note_other") : note;
  }
}

// The definition check stores its findings as codes joined by "; " (ingest model_mapping); people read sentences.
export function mappingNoteText(note: string): string {
  return note
    .split(";")
    .map((n) => n.trim())
    .filter((n) => n !== "")
    .map(noteLine)
    .join(" · ");
}
