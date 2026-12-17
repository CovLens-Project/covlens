import { LABELS_KO } from "@covlens/contracts";
import { labelFor } from "../../../components/ui/labels";
import { fill, formatNumber, nameOr } from "../../../lib/format";

// The shape both the run's snapshot list and the issued bundle's `market` share.
export type MarketItem = {
  provider: string;
  indicator: string;
  period_start: string;
  period_end: string;
  summary: { [key: string]: unknown };
  attribution: string;
};

const p = (key: string) => labelFor("run_progress", key);

// Server decimals keep their digits ("61.40"); only the integer part gets thousands separators.
export function groupDecimal(v: unknown): string {
  if (typeof v === "number") return formatNumber(v);
  if (typeof v !== "string") return "-";
  const m = /^(-?)(\d+)(\.\d+)?$/.exec(v);
  if (!m) return v;
  return `${m[1]}${formatNumber(Number(m[2]))}${m[3] ?? ""}`;
}

function statsOf(summary: MarketItem["summary"]): { name: string; line: string }[] {
  const series = summary.series;
  if (typeof series !== "object" || series === null) return [];
  return Object.entries(series as Record<string, Record<string, unknown> | null>).map(([name, v]) => ({
    name,
    line: fill(p("market_stats"), { name: nameOr(LABELS_KO.market_series, name), mean: groupDecimal(v?.mean), min: groupDecimal(v?.min), max: groupDecimal(v?.max), count: groupDecimal(v?.count ?? 0) }),
  }));
}

// Plain-text lines of one item, shared by the screen and the downloaded HTML so both read the same (D-45).
export function marketLines(i: MarketItem): { name: string; detail: string; stats: string[]; source: string; attribution: string } {
  const covered = i.summary.days_covered;
  const expected = i.summary.days_expected;
  const days = covered !== undefined && expected !== undefined ? fill(p("market_days"), { covered: groupDecimal(covered), expected: groupDecimal(expected) }) : null;
  const period = fill(p("market_period"), { start: i.period_start.slice(0, 10), end: i.period_end.slice(0, 10) });
  return {
    name: nameOr(LABELS_KO.market_indicator, i.indicator),
    detail: `${period}${days ? ` · ${days}` : ""}`,
    stats: statsOf(i.summary).map((x) => x.line),
    source: fill(p("market_source"), { provider: nameOr(LABELS_KO.market_provider, i.provider), indicator: nameOr(LABELS_KO.market_indicator, i.indicator) }),
    attribution: i.attribution,
  };
}

// Items grouped per provider, with the provider's required attribution text exactly as the API gives it (D-45).
export function MarketItems<T extends MarketItem>({ items, keyOf, mutedClass }: { items: readonly T[]; keyOf: (i: T) => string; mutedClass?: string }) {
  const providers = [...new Set(items.map((i) => i.provider))];
  return (
    <>
      {providers.map((provider) => (
        <div key={provider} data-provider={provider}>
          <h3>{nameOr(LABELS_KO.market_provider, provider)}</h3>
          {items
            .filter((i) => i.provider === provider)
            .map((i) => {
              const l = marketLines(i);
              return (
                <div key={keyOf(i)}>
                  <p>
                    <strong>{l.name}</strong> · {l.detail}
                  </p>
                  <ul>
                    {l.stats.map((x) => (
                      <li key={x}>{x}</li>
                    ))}
                  </ul>
                  <p className={mutedClass}>{l.source}</p>
                  <p className={mutedClass}>{l.attribution}</p>
                </div>
              );
            })}
        </div>
      ))}
    </>
  );
}
