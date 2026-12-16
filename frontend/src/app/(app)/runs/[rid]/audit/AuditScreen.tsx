"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { LABELS_KO } from "@covlens/contracts";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { errorText } from "../../../../../lib/errors";
import { fill, formatDateTime } from "../../../../../lib/format";
import runStyles from "../../runs.module.css";

const a = (key: keyof typeof LABELS_KO.audit) => LABELS_KO.audit[key];
const EVENTS = LABELS_KO.audit_event as Record<string, string>;
const ROLES = LABELS_KO.document_role as Record<string, string>;

// An event the dictionary has no words for is shown as its code, never dropped (05 §2.9).
export const eventLabel = (event: string) => EVENTS[event] ?? event;

function actorLabel(actor: string): string {
  if (actor.startsWith("user:")) return a("actor_user");
  if (actor === "agent" || actor === "system") return a("actor_agent");
  return actor;
}

const text = (v: unknown): string => (typeof v === "string" ? v : "");

// Screens 49·50: what was pinned, who did what, what the model was asked, and the neighbouring runs.
export function AuditScreen({ rid }: { rid: string }) {
  const run = useQuery({ queryKey: ["run", rid], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }) });
  const q = useQuery({ queryKey: ["audit", rid], queryFn: () => api.get("/v1/runs/{rid}/audit", { params: { rid } }) });
  if (q.isPending) return <p role="status">{a("loading")}</p>;
  if (q.isError)
    return (
      <p role="alert" className={runStyles.error}>
        {errorText(q.error, a("load_error"))}
      </p>
    );
  const d = q.data;
  const runNo = run.data?.run_no ?? "";
  return (
    <div className={runStyles.page}>
      <h1 className={runStyles.title}>{fill(a("title"), { run_no: runNo })}</h1>
      <p className={runStyles.muted}>{a("intro")}</p>
      <p>
        <Link className={runStyles.link} href={`/runs/${rid}/review/decide`}>
          {a("back")}
        </Link>
      </p>

      <section className={runStyles.panel} aria-label={a("neighbors")}>
        <h2>{a("neighbors")}</h2>
        <p>
          {d.previous_run ? (
            <Link className={runStyles.link} href={`/runs/${d.previous_run.id}/audit`}>
              {fill(a("previous_run"), { run_no: d.previous_run.run_no })} · {labelFor("run_status", d.previous_run.status)}
            </Link>
          ) : (
            <span className={runStyles.muted}>{a("previous_none")}</span>
          )}
          {" · "}
          {d.next_run ? (
            <Link className={runStyles.link} href={`/runs/${d.next_run.id}/audit`}>
              {fill(a("next_run"), { run_no: d.next_run.run_no })} · {labelFor("run_status", d.next_run.status)}
            </Link>
          ) : (
            <span className={runStyles.muted}>{a("next_none")}</span>
          )}
        </p>
      </section>

      <section className={runStyles.panel} aria-label={a("events")}>
        <h2>{a("events")}</h2>
        {d.events.length === 0 ? (
          <p className={runStyles.muted}>{a("events_none")}</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>{a("col_at")}</th>
                <th>{a("col_actor")}</th>
                <th>{a("col_event")}</th>
                <th>{a("col_target")}</th>
              </tr>
            </thead>
            <tbody>
              {d.events.map((e, i) => (
                <tr key={i} data-event={e.event}>
                  <td>{formatDateTime(e.at)}</td>
                  <td>{actorLabel(e.actor)}</td>
                  <td>{eventLabel(e.event)}</td>
                  <td>{e.target ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className={runStyles.panel} aria-label={a("inputs")}>
        <h2>{a("inputs")}</h2>
        {d.input_sets.length === 0 ? <p className={runStyles.muted}>{a("inputs_none")}</p> : null}
        {d.input_sets.map((s, n) => (
          <div key={s.input_set_id} data-input-set={s.input_set_id}>
            <h3>
              {fill(a("round"), { n: n + 1 })}
              {s.previous_input_set_id ? <span className={runStyles.muted}> · {fill(a("round_prev"), { id: s.previous_input_set_id.slice(0, 8) })}</span> : null}
            </h3>
            <ul className={runStyles.list}>
              {s.inputs.map((i, k) => (
                <li key={k}>
                  {ROLES[text(i.role)] ? `${ROLES[text(i.role)]} · ` : ""}
                  {text(i.title)} · {text(i.version_label)}
                  {i.excluded === true ? <span className={runStyles.muted}> · {a("excluded")}</span> : null}
                  {text(i.sha256) ? <span className={runStyles.muted}> · {text(i.sha256).slice(0, 8)}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>

      <section className={runStyles.panel} aria-label={a("rules")}>
        <h2>{a("rules")}</h2>
        {d.rule_version_ids.length === 0 ? (
          <p className={runStyles.muted}>{a("rules_none")}</p>
        ) : (
          <ul className={runStyles.list}>
            {d.rule_version_ids.map((id) => (
              <li key={id}>
                <Link className={runStyles.link} href={`/projects/${run.data?.project.id ?? ""}/rules/${id}`}>
                  {id.slice(0, 8)}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className={runStyles.panel} aria-label={a("llm")}>
        <h2>{a("llm")}</h2>
        {d.llm_calls.length === 0 ? (
          <p className={runStyles.muted}>{a("llm_none")}</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>{a("col_task")}</th>
                <th>{a("col_model")}</th>
                <th>{a("col_calls")}</th>
                <th>{a("col_tokens")}</th>
                <th>{a("col_cost")}</th>
              </tr>
            </thead>
            <tbody>
              {d.llm_calls.map((c) => (
                <tr key={`${c.task}-${c.model}`}>
                  <td>{c.task}</td>
                  <td>{c.model}</td>
                  <td>{c.calls}</td>
                  <td>
                    {c.input_tokens.toLocaleString("en-US")} · {c.output_tokens.toLocaleString("en-US")}
                  </td>
                  <td>{c.cost_usd.toFixed(4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
