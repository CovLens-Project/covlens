"use client";

import { useQuery } from "@tanstack/react-query";
import { Table, type Column } from "../../../components/ui";
import { LABELS_KO, type components } from "@covlens/contracts";
import { labelFor } from "../../../components/ui/labels";
import { ApiError, api } from "../../../lib/api";
import { fill, nameOr } from "../../../lib/format";
import styles from "./runs.module.css";

type CoverageType = components["schemas"]["CoverageType"];
type MarketSnapshotOut = components["schemas"]["MarketSnapshotOut"];

const p = (key: string) => labelFor("run_progress", key);

function ruleCell(c: CoverageType): string {
  if (c.has_rule) return p("rule_yes");
  if (c.missing) return p("rule_missing");
  if (c.confirmed_absent) return p("rule_absent_confirmed");
  return p("rule_not_needed");
}

// A configured slot has its own name; a synthetic slot (key = clause type) reads as the clause type's name.
export function slotName(slotKey: string): string {
  return LABELS_KO.slot_name[slotKey as keyof typeof LABELS_KO.slot_name] ?? nameOr(LABELS_KO.clause_type, slotKey);
}

// A reason that already carries a parenthesis joins with " · " so the brackets never nest.
export function slotText(s: NonNullable<CoverageType["slots"]>[number]): string {
  const status = nameOr(LABELS_KO.slot_status, s.status);
  const reason = s.reason ? nameOr(LABELS_KO.slot_reason, s.reason) : "";
  const why = reason === "" ? "" : reason.includes("(") ? ` · ${reason}` : ` (${reason})`;
  return `${slotName(s.slot_key)} ${status}${why}`;
}

// Coverage of the run's pinned inputs: which clause types have a rule and which are missing. No report yet (404) hides the block.
export function CoveragePanel({ rid }: { rid: string }) {
  const q = useQuery({
    queryKey: ["coverage", rid],
    retry: false,
    queryFn: async () => {
      try {
        return await api.get("/v1/runs/{rid}/coverage", { params: { rid } });
      } catch (e) {
        if (e instanceof ApiError && e.code === "COVERAGE_NOT_FOUND") return null;
        throw e;
      }
    },
  });
  if (!q.data) return null;
  const types = q.data.types;
  const columns: readonly Column<CoverageType>[] = [
    { key: "type", header: p("col_clause_type"), render: (c) => nameOr(LABELS_KO.clause_type, c.clause_type) },
    { key: "n", header: p("col_labelled"), render: (c) => c.labelled_clauses, align: "right" },
    { key: "rule", header: p("col_rule"), render: ruleCell },
    { key: "slots", header: p("slots_label"), render: (c) => (c.slots ?? []).map(slotText).join(", ") || "-" },
  ];
  return (
    <section className={styles.panel} aria-label={p("coverage_title")}>
      <h2>{p("coverage_title")}</h2>
      <p className={styles.muted}>{fill(p("coverage_sub"), { count: types.length, missing: types.filter((c) => c.missing).length })}</p>
      <Table columns={columns} rows={types} rowKey={(c) => c.clause_type} emptyText={p("coverage_title")} />
    </section>
  );
}

function statsOf(s: MarketSnapshotOut): { name: string; line: string }[] {
  const series = s.summary.series;
  if (typeof series !== "object" || series === null) return [];
  return Object.entries(series as Record<string, Record<string, unknown> | null>).map(([name, v]) => ({
    name,
    line: fill(p("market_stats"), { name: nameOr(LABELS_KO.market_series, name), mean: String(v?.mean ?? "-"), min: String(v?.min ?? "-"), max: String(v?.max ?? "-"), count: String(v?.count ?? 0) }),
  }));
}

// Market indicators per provider, with the provider's required attribution text exactly as the API gives it (D-45).
// `unavailable` is the run's own `market_unavailable` warning: without it an empty list shows nothing (an asset with no market indicators).
export function MarketPanel({ rid, unavailable = false }: { rid: string; unavailable?: boolean }) {
  const q = useQuery({ queryKey: ["market", rid], queryFn: () => api.get("/v1/runs/{rid}/market-snapshots", { params: { rid } }) });
  const items = q.data?.items ?? [];
  if (items.length === 0) {
    if (!unavailable || !q.isSuccess) return null;
    return (
      <section className={styles.panel} aria-label={p("market_title")}>
        <h2>{p("market_title")}</h2>
        <p className={styles.muted}>{p("market_unavailable")}</p>
      </section>
    );
  }
  const providers = [...new Set(items.map((i) => i.provider))];
  return (
    <section className={styles.panel} aria-label={p("market_title")}>
      <h2>{p("market_title")}</h2>
      {providers.map((provider) => (
        <div key={provider} data-provider={provider}>
          <h3>{nameOr(LABELS_KO.market_provider, provider)}</h3>
          {items
            .filter((i) => i.provider === provider)
            .map((i) => {
              const days = i.summary.days_covered !== undefined && i.summary.days_expected !== undefined ? fill(p("market_days"), { covered: String(i.summary.days_covered), expected: String(i.summary.days_expected) }) : null;
              return (
                <div key={i.id}>
                  <p>
                    <strong>{nameOr(LABELS_KO.market_indicator, i.indicator)}</strong> · {fill(p("market_period"), { start: i.period_start.slice(0, 10), end: i.period_end.slice(0, 10) })}
                    {days ? ` · ${days}` : ""}
                  </p>
                  <ul>
                    {statsOf(i).map((x) => (
                      <li key={x.name}>{x.line}</li>
                    ))}
                  </ul>
                  <p className={styles.muted}>{fill(p("market_source"), { provider: nameOr(LABELS_KO.market_provider, i.provider), indicator: nameOr(LABELS_KO.market_indicator, i.indicator) })}</p>
                  <p className={styles.muted}>{i.attribution}</p>
                </div>
              );
            })}
        </div>
      ))}
    </section>
  );
}
