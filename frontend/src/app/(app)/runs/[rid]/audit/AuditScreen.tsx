"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { LABELS_KO } from "@covlens/contracts";
import { Table } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { api } from "../../../../../lib/api";
import { errorText } from "../../../../../lib/errors";
import { eventLabel, isSystemActor } from "../../../../../lib/audit";
import { fill, formatDateTime, keyName } from "../../../../../lib/format";
import runStyles from "../../runs.module.css";

const a = (key: keyof typeof LABELS_KO.audit) => LABELS_KO.audit[key];
const ROLES = LABELS_KO.document_role as Record<string, string>;

export { eventLabel };

function actorLabel(actor: string): string {
  if (actor.startsWith("user:")) return a("actor_user");
  if (actor === "agent") return a("actor_agent");
  if (isSystemActor(actor)) return a("actor_system");
  return actor;
}

const text = (v: unknown): string => (typeof v === "string" ? v : "");

const AUDIT = LABELS_KO.audit as Record<string, string>;
const taskLabel = (task: string): string => (LABELS_KO.llm_task as Record<string, string>)[task] ?? AUDIT.task_other ?? task;

// "claude-haiku-5-5" -> "Claude Haiku 5.5": the model's own name, not its API id.
export function modelLabel(model: string): string {
  const m = /^claude-([a-z]+)-(\d+)(?:-(\d+))?$/.exec(model);
  if (!m) return model;
  const family = (m[1] ?? "").charAt(0).toUpperCase() + (m[1] ?? "").slice(1);
  return `Claude ${family} ${m[2] ?? ""}${m[3] ? `.${m[3]}` : ""}`;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// A target is an id, a digest or a key; ids are cut to their first block, keys read in Korean.
export function targetLabel(target: string | null | undefined): string {
  if (!target) return "";
  if (UUID.test(target) || /^[0-9a-f]{32,}$/i.test(target)) return `#${target.slice(0, 8)}`;
  return keyName(target);
}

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
          <Table
            columns={[
              { key: "at", header: a("col_at"), render: (e) => formatDateTime(e.at) },
              { key: "actor", header: a("col_actor"), render: (e) => actorLabel(e.actor) },
              { key: "event", header: a("col_event"), render: (e) => <span data-event={e.event}>{eventLabel(e.event)}</span> },
              { key: "target", header: a("col_target"), render: (e) => targetLabel(e.target) },
            ]}
            // The same actor can log the same event on the same target in one second (one per finding), so the position joins the key.
            rows={d.events.map((e, i) => ({ ...e, i }))}
            rowKey={(e) => `${e.i}-${e.at}-${e.actor}-${e.event}-${e.target ?? ""}`}
            emptyText={a("events_none")}
          />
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
          <Table
            columns={[
              { key: "task", header: a("col_task"), render: (c) => taskLabel(c.task) },
              { key: "model", header: a("col_model"), render: (c) => modelLabel(c.model) },
              { key: "calls", header: a("col_calls"), render: (c) => c.calls },
              { key: "tokens", header: a("col_tokens"), render: (c) => `${c.input_tokens.toLocaleString("en-US")} · ${c.output_tokens.toLocaleString("en-US")}` },
              { key: "cost", header: a("col_cost"), render: (c) => c.cost_usd.toFixed(4) },
            ]}
            rows={d.llm_calls.map((c, i) => ({ ...c, i }))}
            rowKey={(c) => `${c.i}-${c.task}-${c.model}`}
            emptyText={a("llm_none")}
          />
        )}
      </section>
    </div>
  );
}
