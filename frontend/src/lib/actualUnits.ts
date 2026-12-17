// Energy units add up over a month; levels and ratios (%, prices, hours of a state) are averaged instead.
// Only chooses which of the server's two figures the table shows; it never feeds a verdict (D-58).
export type BucketAggregate = "sum" | "mean";

const ENERGY_UNIT = /^[kMGT]?Wh$/i;

export function bucketAggregateFor(unit: string | null | undefined): BucketAggregate {
  return unit !== null && unit !== undefined && ENERGY_UNIT.test(unit.trim()) ? "sum" : "mean";
}
