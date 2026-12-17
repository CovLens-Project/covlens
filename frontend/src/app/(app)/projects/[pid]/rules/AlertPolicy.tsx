"use client";

import { useQuery } from "@tanstack/react-query";
import { Table } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { errorText } from "../../../../../lib/errors";
import { metricName } from "../../../../../lib/format";
import styles from "../../projects.module.css";

const r = (key: string) => labelFor("rules", key);

// Screen 20, read only. A null value means the asset's check has no such threshold, so it reads "not applicable", never blank.
export function AlertPolicy({ pid }: { pid: string }) {
  const q = useQuery({ queryKey: ["alert-policy", pid], queryFn: () => api.get("/v1/projects/{pid}/alert-policy", { params: { pid } }) });
  if (q.isPending) return <p role="status">{labelFor("projects", "loading")}</p>;
  if (q.isError)
    return (
      <p role="alert" className={styles.error}>
        {errorText(q.error, labelFor("projects", "load_error"))}
      </p>
    );
  const p = q.data;
  const indicators = p.market_indicators ?? [];
  const rows: [string, string][] = [
    [r("policy_config"), p.config_key],
    [r("policy_margin"), p.margin_caution_ratio ?? r("not_applicable")],
    [r("policy_material"), p.material_deviation_ratio ?? r("not_applicable")],
    [r("policy_indicators"), indicators.length === 0 ? r("not_applicable") : indicators.join(", ")],
  ];
  return (
    <>
      <p className={styles.muted}>{r("policy_note")}</p>
      <dl className={styles.cards}>
        {rows.map(([k, v]) => (
          <div key={k} className={styles.card}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <h3>{r("policy_factor_tree")}</h3>
      <Table
        columns={[
          { key: "metric", header: r("col_metric"), render: (x) => metricName(x.metric) },
          { key: "by", header: r("col_decompose"), render: (x) => x.decompose_by },
          { key: "res", header: r("col_residual"), render: (x) => x.residual_threshold_ratio },
        ]}
        rows={p.factor_tree ?? []}
        rowKey={(x) => `${x.metric}-${x.decompose_by}`}
        emptyText={r("policy_none")}
      />
      <h3>{r("policy_causes")}</h3>
      <Table
        columns={[
          { key: "key", header: r("col_cause_key"), render: (x) => x.key },
          { key: "name", header: r("col_cause_name"), render: (x) => x.name_ko },
        ]}
        rows={p.cause_dictionary ?? []}
        rowKey={(x) => x.key}
        emptyText={r("policy_none")}
      />
    </>
  );
}
