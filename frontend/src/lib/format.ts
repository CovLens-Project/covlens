import { LABELS_KO } from "@covlens/contracts";

// Fills `{name}` placeholders of a label from the dictionary. A missing value throws instead of leaving a hole.
export function fill(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, name: string) => {
    const value = values[name];
    if (value === undefined) throw new Error(`Missing label value: ${name}`);
    return String(value);
  });
}

// Timestamps arrive in UTC; people read them in Korea time (wireframe v3: "2025. 01. 18. 오전 09:12").
const DATE_TIME = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: true,
});

// "12-17 19:44" in Korea time: the short form of a run's intake time.
const SHORT_DATE_TIME = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

export function formatShortDateTime(iso: string): string {
  const parts = Object.fromEntries(SHORT_DATE_TIME.formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return `${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`;
}

export function formatDateTime(iso: string): string {
  return DATE_TIME.format(new Date(iso));
}

// 1,400 MW reads as 1.4 GW in the asset line.
export function formatCapacity(q: { value: number; unit: string }): string {
  return `${q.value.toLocaleString("en-US")} ${unitName(q.unit)}`;
}

// Thousands separators for every figure on screen (823,480). The value is the server's; only its grouping is added here.
export function formatNumber(value: number): string {
  return value.toLocaleString("ko-KR", { maximumFractionDigits: 6 });
}

// Name of a code from a label group, or the code itself when the dictionary has none. Used where the
// server may send a code the dictionary does not know yet (a new formula, an old stored value).
// English unit codes (days, hours) read in Korean; symbols such as MWh or % stay as they are.
export function unitName(unit: string): string {
  return nameOr(LABELS_KO.unit, unit);
}

// Korean names that are words, not counters: "0.95 비율", not "0.95비율".
const SPACED_UNIT_WORDS: ReadonlySet<string> = new Set(["비율", "날짜"]);

// "87%" and "152일" stick to their number; a symbol (823,480 MWh) or a word such as 비율 keeps a space.
export function joinUnit(text: string, name: string): string {
  if (!name) return text;
  const stick = name === "%" || (/^[가-힣]+$/.test(name) && !SPACED_UNIT_WORDS.has(name));
  return `${text}${stick ? "" : " "}${name}`;
}

// Folder names the seed uses read in Korean; a folder a person typed stays as typed.
export function folderName(folder: string): string {
  return (LABELS_KO.documents as Record<string, string>)[`folder_name_${folder}`] ?? folder;
}

// Unit of a calc input: the record's own, else the unit the formula's input always has (calc records
// store names and values only, so "rated_capacity_mw" is in MW by definition). Empty when unknown.
export function calcInputUnit(name: string, unit: string | null | undefined): string {
  if (unit) return unitName(unit);
  return nameOr(LABELS_KO.calc_input_unit, name) === name ? "" : nameOr(LABELS_KO.calc_input_unit, name);
}

export function nameOr(table: Record<string, string>, code: string): string {
  return table[code] ?? code;
}

// Name of a rule slot: its own name, else the clause type it checks (change_in_law), else keyName.
export function slotName(slot: string): string {
  return keyName(slot);
}

// Korean name of a metric key (availability_pct, outage_hours ...). A key the dictionary lacks reads
// through keyName, so no snake_case reaches the screen.
export function metricName(metric: string): string {
  return (LABELS_KO.metric as Record<string, string>)[metric] ?? keyName(metric);
}

// A stored key (no spaces, ASCII, e.g. "availability_pct_model_assumption") rather than a name a person typed.
export const isKeyText = (text: string): boolean => /^[a-z][a-z0-9]*(?:[_.:][a-z0-9_.:()#/-]*)+$/i.test(text);

const KEY_TABLES = [LABELS_KO.slot_name, LABELS_KO.clause_type, LABELS_KO.metric] as readonly Record<string, string>[];

// Name of a key that an LLM proposed or an older run stored. The longest dictionary key it starts
// with names it ("availability_pct_model_assumption" -> 가용률); one with no known start gets a plain
// sentence instead of the code. Text that is not a key (a Korean name a person typed) stays as typed.
export function keyName(key: string): string {
  for (const table of KEY_TABLES) if (table[key]) return table[key];
  if (!isKeyText(key)) return key;
  let best = "";
  let name = "";
  for (const table of KEY_TABLES)
    for (const [k, v] of Object.entries(table)) if (k.length > best.length && key.startsWith(`${k}_`)) [best, name] = [k, v];
  return name || (LABELS_KO.findings as Record<string, string>).title_unnamed || key;
}

// Commas in the integer part only; sign and decimals stay exactly as the server sent them ("1234567.50" -> "1,234,567.50").
// A number is grouped as it is; anything that is not a number or a decimal string shows as "-".
export function groupDecimal(value: unknown): string {
  if (typeof value === "number") return formatNumber(value);
  if (typeof value !== "string") return "-";
  const m = /^(-?)(\d+)(\.\d+)?$/.exec(value);
  if (!m) return value;
  return `${m[1]}${m[2]!.replace(/\B(?=(\d{3})+$)/g, ",")}${m[3] ?? ""}`;
}

// The backend sends "2025-04-01/2026-03-31" for an unnamed period; people read it as a range.
const ISO_RANGE = /^(\d{4}-\d{2}-\d{2})\/(\d{4}-\d{2}-\d{2})$/;

// Period of a run: its label, else start ~ end, else null (the caller shows "-").
export function periodText(r: { period_label?: string | null; period_start?: string | null; period_end?: string | null }): string | null {
  if (r.period_label) return r.period_label.replace(ISO_RANGE, "$1 ~ $2");
  return r.period_start && r.period_end ? `${r.period_start} ~ ${r.period_end}` : null;
}

// Period name of a RunDetail (its nested period object), "-" when the run has none.
export function runPeriodText(run: { period_label?: string | null; period: { start?: string | null; end?: string | null } }): string {
  return periodText({ period_label: run.period_label, period_start: run.period.start, period_end: run.period.end }) ?? "-";
}

// Joins the parts that exist so a missing one leaves no empty " ·  · " piece.
export function joinMeta(parts: readonly (string | null | undefined)[]): string {
  return parts.filter((p): p is string => typeof p === "string" && p.trim() !== "").join(" · ");
}

// Unit of a calc input read from its name (the calc record stores none per input). The formula
// names follow one rule: the suffix is the unit (rated_capacity_mw, outage_mwh, availability_pct).
const NAME_UNITS: readonly [RegExp, string][] = [
  [/_mwh$/, "MWh"],
  [/_mw$/, "MW"],
  [/_pct$/, "%"],
  [/(^|_)days$/, "days"],
  [/(^|_)hours($|_)/, "hours"],
  [/^months_/, "months"],
  [/(^|_)years$/, "years"],
];
export function inputUnit(name: string): string {
  const hit = NAME_UNITS.find(([rx]) => rx.test(name));
  return hit ? unitName(hit[1]) : "";
}

// "84.2시간", "80.96%" stick to the number; a symbol such as MWh keeps its space.
export function withNameUnit(text: string, name: string): string {
  const unit = inputUnit(name);
  if (unit === "" || text === "-" || text === "") return text;
  return unit === "%" || /[가-힣]/.test(unit) ? `${text}${unit}` : `${text} ${unit}`;
}

// The calc record's one number is this output of its formula (compare_core.PRIMARY_RESULT).
export const PRIMARY_OUTPUT: Readonly<Record<string, string>> = {
  "vl.availability": "availability_pct",
  "vl.margin_to_min": "margin_mwh",
  "vl.minimum_ratio_from_mwh": "minimum_ratio",
  "vl.target_gap": "gap_mwh",
  "vl.model_deviation": "deviation_mwh",
  "vl.deviation_factors": "residual_mwh",
};
