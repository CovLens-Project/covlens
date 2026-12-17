"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { components } from "@covlens/contracts";
import { MappingStatusBadge } from "../../../../../../../components/ui";
import { labelFor } from "../../../../../../../components/ui/labels";
import { api } from "../../../../../../../lib/api";
import { errorText } from "../../../../../../../lib/errors";
import { fill } from "../../../../../../../lib/format";
import styles from "../../../../projects.module.css";
import { ProjectFrame } from "../../../ProjectHeader";

type MappingDetail = components["schemas"]["MappingDetail"];

const m = (key: string) => labelFor("mappings", key);

const NOTE: Record<MappingDetail["status"], string> = { proposed: "proposed_note", approved: "approved_note", run_approved: "run_approved_note" };

function Fields({ mapping }: { mapping: MappingDetail }) {
  const rows: [string, string][] = [
    [m("field_value"), mapping.value ?? m("value_missing")],
    [m("field_unit"), mapping.unit ?? "-"],
    [m("field_cell"), `${mapping.sheet}!${mapping.cell}`],
    [m("field_row"), mapping.row_label ?? "-"],
  ];
  return (
    <dl className={styles.cards}>
      {rows.map(([k, v]) => (
        <div key={k} className={styles.card}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

// Screen 19: the cell's own formula and the cells it reads, so a person can follow the number back.
function FormulaTrace({ mapping }: { mapping: MappingDetail }) {
  return (
    <section className={styles.panel} aria-label={m("formula_title")}>
      <h2>{m("formula_title")}</h2>
      {mapping.formula ? (
        <>
          <p>
            {m("formula")}: <code>{mapping.formula}</code>
          </p>
          <h3>{m("refs_title")}</h3>
          <ul>
            {(mapping.formula_refs ?? []).map((r) => (
              <li key={`${r.sheet}!${r.cell}`} data-resolved={r.resolved}>
                {r.sheet}!{r.cell}
                {r.row_label ? ` · ${r.row_label}` : ""} · {r.resolved ? `${r.value ?? m("value_missing")}${r.unit ? ` ${r.unit}` : ""}` : m("ref_unresolved")}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className={styles.muted}>{m("no_formula")}</p>
      )}
    </section>
  );
}

function Approvals({ mapping }: { mapping: MappingDetail }) {
  const approvals = mapping.approvals ?? [];
  return (
    <section className={styles.panel} aria-label={m("approvals_title")}>
      <h2>{m("approvals_title")}</h2>
      {approvals.length === 0 ? <p className={styles.muted}>{m("no_approvals")}</p> : null}
      <ul>
        {approvals.map((a) => (
          <li key={`${a.approved_by}-${a.approved_at}`}>
            {m("approved_by")} {a.approved_by.slice(0, 8)} · {m("approved_at")} {a.approved_at} · {labelFor("approval_scope", "long_term")}
            {a.run_id ? ` · ${fill(m("approval_run"), { run: a.run_id.slice(0, 8) })}` : ""}
            {a.revoked_reason ? ` · ${m("revoked_reason")}: ${a.revoked_reason}` : ""}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function MappingDetailScreen({ pid, mid }: { pid: string; mid: string }) {
  const query = useQuery({ queryKey: ["mapping", mid], queryFn: () => api.get("/v1/mappings/{mid}", { params: { mid } }) });
  const mapping = query.data;
  return (
    <ProjectFrame pid={pid} active="rules">
      <p>
        <Link className={styles.link} href={`/projects/${pid}/rules?tab=mappings`}>
          {m("back")}
        </Link>
      </p>
      {query.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {query.isError ? (
        <p role="alert" className={styles.error}>
          {errorText(query.error, labelFor("projects", "load_error"))}
        </p>
      ) : null}
      {mapping ? (
        <>
          <section className={styles.panel}>
            <h2 className={styles.row}>
              {m("detail_title")} · {mapping.metric}
              <MappingStatusBadge status={mapping.status} />
            </h2>
            <p role="note">{m(NOTE[mapping.status])}</p>
            {mapping.definition_note ? <p>{mapping.definition_note}</p> : null}
            <Fields mapping={mapping} />
            <p className={styles.muted}>{m("approve_elsewhere")}</p>
          </section>
          <FormulaTrace mapping={mapping} />
          <Approvals mapping={mapping} />
        </>
      ) : null}
    </ProjectFrame>
  );
}
