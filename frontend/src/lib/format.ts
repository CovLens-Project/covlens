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

const CALC_UNITS: Record<string, string | undefined> = LABELS_KO.calc_value_unit;

// Unit of a calc value: the record's own, else the unit the formula's value always has (calc records
// store names and values only, so "rated_capacity_mw" is in MW by definition). Empty when unknown.
export function calcInputUnit(name: string, unit?: string | null): string {
  return unit ? unitName(unit) : (CALC_UNITS[name] ?? "");
}

// "80.96%", "152일", "117,880 MWh"; no word unit when the name already says it ("가용률(비율)"); % always sits on the number.
export function withCalcUnit(name: string, label: string, value: string): string {
  const unit = calcInputUnit(name);
  if (!unit || (unit !== "%" && label.includes(`(${unit})`))) return value;
  return /^(%|일|개월|년)$/.test(unit) ? `${value}${unit}` : `${value} ${unit}`;
}

export function nameOr(table: Record<string, string>, code: string): string {
  return table[code] ?? code;
}

// Korean name of a metric key (availability_pct, outage_hours ...); a key the dictionary lacks shows as it is.
export function metricName(metric: string): string {
  return nameOr(LABELS_KO.metric, metric);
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
