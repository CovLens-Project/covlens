"use client";

import { useQuery } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import type { components } from "@covlens/contracts";
import { Pager, Table, type Column } from "../../../components/ui";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { fill, periodText } from "../../../lib/format";
import { AssetForm } from "./AssetForm";
import { AssetCell, ReadinessTag, VerdictSummary, riskRank } from "./AssetCell";
import styles from "./ProjectList.module.css";

type ProjectSummary = components["schemas"]["ProjectSummary"];

const t = (key: string) => labelFor("projects", key);
const PAGE_SIZE = 20;

type Archive = "active" | "archived" | "all";
type Sort = "risk" | "name" | "test_date";
type Filters = { assetType: string; strategy: string; country: string; readiness: string };
const NO_FILTERS: Filters = { assetType: "", strategy: "", country: "", readiness: "" };

const assetTypeOf = (p: ProjectSummary) => p.profile?.asset_type ?? "";
const strategyOf = (p: ProjectSummary) => p.profile?.strategy ?? "";
const countryOf = (p: ProjectSummary) => p.profile?.country ?? "";
const readinessOf = (p: ProjectSummary) => p.readiness ?? "";

function searchText(p: ProjectSummary): string {
  const prof = p.profile;
  const parts = [p.name, p.code];
  if (prof) parts.push(labelFor("strategy", prof.strategy), labelFor("country", prof.country), labelFor("asset_type", prof.asset_type));
  return parts.join(" ").normalize("NFC").toLowerCase();
}

// Wireframe v3 order: worst verdict first, then the asset with more open review work.
const byRisk = (a: ProjectSummary, b: ProjectSummary) =>
  riskRank(a.latest_run?.counts) - riskRank(b.latest_run?.counts) || (b.review_pending ?? 0) - (a.review_pending ?? 0);
const byName = (a: ProjectSummary, b: ProjectSummary) => a.name.localeCompare(b.name, "ko");
// Assets without a test date go last, as in the wireframe ("9" sentinel).
const byTestDate = (a: ProjectSummary, b: ProjectSummary) => (a.next_test_date ?? "9").localeCompare(b.next_test_date ?? "9");
const SORTS: Record<Sort, (a: ProjectSummary, b: ProjectSummary) => number> = { risk: byRisk, name: byName, test_date: byTestDate };

function visible(items: readonly ProjectSummary[], q: string, archive: Archive, f: Filters, sort: Sort): ProjectSummary[] {
  const needle = q.normalize("NFC").trim().toLowerCase();
  return items
    .filter((p) => archive === "all" || (archive === "archived") === Boolean(p.archived))
    .filter((p) => !f.assetType || assetTypeOf(p) === f.assetType)
    .filter((p) => !f.strategy || strategyOf(p) === f.strategy)
    .filter((p) => !f.country || countryOf(p) === f.country)
    .filter((p) => !f.readiness || readinessOf(p) === f.readiness)
    .filter((p) => !needle || searchText(p).includes(needle))
    .sort(SORTS[sort]);
}

type HeadFilterProps = {
  label: string;
  value: string;
  options: readonly { value: string; label: string }[];
  onChange: (value: string) => void;
};

// Column header with its own select, as in the wireframe (.thf).
function HeadFilter({ label, value, options, onChange }: HeadFilterProps) {
  return (
    <label className={styles.thf}>
      {label}
      <select aria-label={fill(t("filter_label"), { label })} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("filter_all")}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function distinct(items: readonly ProjectSummary[], pick: (p: ProjectSummary) => string, group: "asset_type" | "strategy" | "country" | "readiness") {
  return [...new Set(items.map(pick).filter(Boolean))].map((v) => ({ value: v, label: labelFor(group, v) }));
}

export function ProjectList() {
  const query = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects", { query: { limit: 500 } }) });
  const [q, setQ] = useState("");
  const [archive, setArchive] = useState<Archive>("active");
  const [sort, setSort] = useState<Sort>("risk");
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [page, setPage] = useState(1);
  // "?new=1" opens the registration form so the dashboard can link straight to it.
  const search = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const creating = search.get("new") === "1";

  const items = useMemo(() => query.data?.items ?? [], [query.data]);
  const rows = useMemo(() => visible(items, q, archive, filters, sort), [items, q, archive, filters, sort]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const current = Math.min(page, pages);
  const pageRows = rows.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE);

  const setFilter = (key: keyof Filters) => (value: string) => {
    setFilters((f) => ({ ...f, [key]: value }));
    setPage(1);
  };

  const columns: readonly Column<ProjectSummary>[] = [
    {
      key: "asset",
      header: <HeadFilter label={t("col_asset_type")} value={filters.assetType} options={distinct(items, assetTypeOf, "asset_type")} onChange={setFilter("assetType")} />,
      render: (p) => <AssetCell project={p} />,
    },
    {
      key: "strategy",
      header: <HeadFilter label={t("col_strategy")} value={filters.strategy} options={distinct(items, strategyOf, "strategy")} onChange={setFilter("strategy")} />,
      render: (p) => (p.profile ? labelFor("strategy", p.profile.strategy) : t("none")),
    },
    {
      key: "country",
      header: <HeadFilter label={t("col_country")} value={filters.country} options={distinct(items, countryOf, "country")} onChange={setFilter("country")} />,
      render: (p) => (p.profile ? labelFor("country", p.profile.country) : t("none")),
    },
    {
      key: "readiness",
      header: <HeadFilter label={t("col_readiness")} value={filters.readiness} options={distinct(items, readinessOf, "readiness")} onChange={setFilter("readiness")} />,
      render: (p) => <ReadinessTag readiness={p.readiness} />,
    },
    { key: "check", header: t("col_latest_check"), render: (p) => (p.latest_run ? periodText(p.latest_run) : null) ?? t("none") },
    { key: "verdict", header: t("col_verdict"), render: (p) => <VerdictSummary counts={p.latest_run?.counts} /> },
    {
      key: "review",
      header: t("col_review"),
      render: (p) => (p.review_pending === null || p.review_pending === undefined ? t("none") : fill(t("review_count"), { count: p.review_pending })),
    },
  ];

  return (
    <div className={styles.page}>
      <div className={styles.head}>
        <div>
          <h1 className={styles.title}>{t("title")}</h1>
          <p className={styles.sub}>{fill(t("list_subtitle"), { count: query.data?.total ?? 0 })}</p>
        </div>
        <button type="button" className={styles.primary} onClick={() => router.replace(`${pathname}?new=1`)}>
          ＋ {t("add_asset")}
        </button>
      </div>
      <section className={styles.panel}>
        <div className={styles.afilter}>
          <input
            type="search"
            placeholder={t("search_placeholder")}
            aria-label={t("search_label")}
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
          />
          <label>
            {t("archive")}
            <select
              value={archive}
              onChange={(e) => {
                setArchive(e.target.value as Archive);
                setPage(1);
              }}
            >
              <option value="active">{t("archive_active")}</option>
              <option value="archived">{t("archive_archived")}</option>
              <option value="all">{t("archive_all")}</option>
            </select>
          </label>
          <label>
            {t("sort")}
            <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
              <option value="risk">{t("sort_risk")}</option>
              <option value="name">{t("sort_name")}</option>
              <option value="test_date">{t("sort_test_date")}</option>
            </select>
          </label>
        </div>
        {query.isPending ? <p role="status">{t("loading")}</p> : null}
        {query.isError ? (
          <p role="alert" className={styles.error}>
            {query.error.message}
          </p>
        ) : null}
        {query.data ? (
          <>
            <Table columns={columns} rows={pageRows} rowKey={(p) => p.id} emptyText={items.length === 0 ? t("empty") : t("empty_filtered")} />
            {items.length > 0 && rows.length === 0 ? <p className={styles.hint}>{t("empty_filtered_hint")}</p> : null}
            <Pager total={rows.length} page={current} pageSize={PAGE_SIZE} onPage={setPage} />
          </>
        ) : null}
      </section>
      {creating ? <AssetForm onClose={() => router.replace(pathname)} /> : null}
    </div>
  );
}
