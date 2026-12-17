"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { LABELS_KO, type components } from "@covlens/contracts";
import { Button } from "../../../../../components/ui";
import { api } from "../../../../../lib/api";
import { useSession } from "../../../../../lib/auth";
import { errorText } from "../../../../../lib/errors";
import { describeEvidence } from "../findings/format";
import { fill, runPeriodText } from "../../../../../lib/format";
import { rowTitle } from "../../../../../lib/rowTitle";
import { hasRole } from "../../../../../lib/roles";
import { RunFrame } from "../../RunFrame";
import runStyles from "../../runs.module.css";
import styles from "./report.module.css";
import { issueLabel, issuesAt, type ValidationIssue } from "./draftIssues";

type ReportDraft = components["schemas"]["ReportDraft"];
type DraftPut = components["schemas"]["ReportDraftPutRequest"];

const t = (key: keyof typeof LABELS_KO.report_edit) => LABELS_KO.report_edit[key];

type EditSentence = { text: string; evidence_ids: string[] };
type EditSection = { id: number; key: string; title: string; human: boolean; sentences: EditSentence[] };

// 03 §4.8: a paragraph the person added is keyed by its position (`p3`) and titled with that key.
const isHumanKey = (key: string, title: string) => /^p\d+$/.test(key) && title === key;

function toEdit(draft: ReportDraft): EditSection[] {
  return draft.sections.map((s, i) => ({
    id: i,
    key: s.key,
    title: rowTitle(s.key, s.title),
    human: isHumanKey(s.key, s.title),
    sentences: s.sentences.map((x) => ({ text: x.text, evidence_ids: (x.evidence ?? []).map((e) => e.evidence_id) })),
  }));
}

export function toPutBody(sections: readonly EditSection[]): DraftPut {
  return { sections: sections.map((s, i) => ({ key: s.human ? `p${i}` : s.key, sentences: s.sentences.map((x) => ({ text: x.text, evidence_ids: x.evidence_ids })) })) };
}

function Editor({ run, draft, canEdit, onSaved }: { run: components["schemas"]["RunDetail"]; draft: ReportDraft; canEdit: boolean; onSaved: (version: number) => void }) {
  const qc = useQueryClient();
  const [sections, setSections] = useState<EditSection[]>(() => toEdit(draft));
  const [nextId, setNextId] = useState(1000);
  const dirty = JSON.stringify(toPutBody(sections)) !== JSON.stringify(toPutBody(toEdit(draft)));
  const save = useMutation({
    mutationFn: () => api.put("/v1/runs/{rid}/report-draft", { params: { rid: run.id }, body: toPutBody(sections) }),
    onSuccess: async (out) => {
      qc.setQueryData(["report-draft", run.id], out);
      onSaved(out.version);
      await qc.invalidateQueries({ queryKey: ["run", run.id] });
    },
  });
  const savedIssues = draft.validation.issues ?? [];
  const issues: readonly ValidationIssue[] = dirty ? [] : savedIssues;
  const setSection = (id: number, fn: (s: EditSection) => EditSection) => setSections(sections.map((s) => (s.id === id ? fn(s) : s)));
  const edited = draft.edited_by !== null;
  // A new sentence needs a source too (03 §4.8): the picker offers what this run's draft already cites.
  const known = new Map<string, Parameters<typeof describeEvidence>[0]>();
  for (const sec of draft.sections) for (const x of sec.sentences) for (const e of x.evidence ?? []) known.set(e.evidence_id, e);
  // Readable name from the evidence the draft carries (document and clause, cell, formula); the raw id only when the response has nothing to name it by.
  const evidenceName = (id: string) => {
    const e = known.get(id);
    return e ? describeEvidence(e) : id;
  };
  const setEvidence = (sid: number, n: number, fn: (ids: string[]) => string[]) =>
    setSection(sid, (cur) => ({ ...cur, sentences: cur.sentences.map((y, j) => (j === n ? { ...y, evidence_ids: fn(y.evidence_ids) } : y)) }));

  return (
    <section className={runStyles.panel} aria-label={fill(t("title"), { name: run.project.name, period: runPeriodText(run) })}>
      <h2 className={runStyles.panelTitle}>{fill(t("title"), { name: run.project.name, period: runPeriodText(run) })}</h2>
      <p className={runStyles.muted}>{t("lead")}</p>
      <div className={styles.bar}>
        <span className={styles.barSide}>
          <span className={styles.tag}>{edited ? t("tag_edited") : t("tag_auto")}</span>
          <b>{fill(t("version"), { n: draft.version })}</b>
        </span>
        <span className={styles.barSide}>
          <Button onClick={() => setSections(toEdit(draft))} disabled={!dirty || save.isPending}>
            {t("reset")}
          </Button>
          <Button kind="primary" disabled={!canEdit || !dirty || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? t("saving") : t("save")}
          </Button>
        </span>
      </div>
      {dirty ? (
        <p className={runStyles.warn} role="status">
          {t("dirty")}
        </p>
      ) : draft.validation.passed ? (
        <p className={styles.ok} role="status">
          ✓ {t("passed")}
        </p>
      ) : (
        <p className={runStyles.error} role="status">
          {fill(t("has_issues"), { count: savedIssues.length })}
        </p>
      )}
      {save.isError ? (
        <p role="alert" className={runStyles.error}>
          {errorText(save.error, t("save_error"))}
        </p>
      ) : null}
      {sections.map((s) => {
        const sectionIssues = issuesAt(issues, s.key, null);
        return (
          <div key={s.id} className={styles.section} data-section={s.key}>
            <h3>{s.human ? t("human_title") : s.title}</h3>
            {sectionIssues.length > 0 ? (
              <ul className={styles.issues} aria-label={t("section_issue")}>
                {sectionIssues.map((i, n) => (
                  <li key={n}>
                    {issueLabel(i)}
                    {i.detail ? <span className={styles.detail}>{i.detail}</span> : null}
                  </li>
                ))}
              </ul>
            ) : null}
            {s.sentences.map((x, n) => {
              const here = issuesAt(issues, s.key, n);
              const label = `${s.human ? t("human_title") : s.title} ${fill(t("sentence"), { n: n + 1 })}`;
              return (
                <div key={n} className={`${styles.sentence} ${here.length > 0 ? styles.sentenceBad : ""}`} data-sentence={n}>
                  <textarea
                    aria-label={label}
                    value={x.text}
                    disabled={!canEdit}
                    onChange={(e) => setSection(s.id, (cur) => ({ ...cur, sentences: cur.sentences.map((y, j) => (j === n ? { ...y, text: e.target.value } : y)) }))}
                  />
                  <span className={styles.sentenceSide}>
                    <small className={runStyles.muted}>{x.evidence_ids.length > 0 ? fill(t("evidence_n"), { n: x.evidence_ids.length }) : t("evidence_none")}</small>
                    {x.evidence_ids.map((id) => (
                      <small key={id} className={runStyles.muted}>
                        {evidenceName(id)}{" "}
                        <button type="button" aria-label={`${t("evidence_remove")} ${id}`} disabled={!canEdit} onClick={() => setEvidence(s.id, n, (ids) => ids.filter((v) => v !== id))}>
                          ×
                        </button>
                      </small>
                    ))}
                    <select
                      aria-label={`${label} ${t("evidence_add")}`}
                      value=""
                      disabled={!canEdit}
                      onChange={(e) => {
                        const v = e.target.value;
                        if (v !== "") setEvidence(s.id, n, (ids) => (ids.includes(v) ? ids : [...ids, v]));
                      }}
                    >
                      <option value="">{t("evidence_pick")}</option>
                      {[...known.keys()].filter((id) => !x.evidence_ids.includes(id)).map((id) => (
                        <option key={id} value={id}>
                          {evidenceName(id)}
                        </option>
                      ))}
                    </select>
                    <Button disabled={!canEdit} onClick={() => setSection(s.id, (cur) => ({ ...cur, sentences: cur.sentences.filter((_, j) => j !== n) }))}>
                      {t("delete_sentence")}
                    </Button>
                  </span>
                  {here.length > 0 ? (
                    <ul className={styles.issues} aria-label={label}>
                      {here.map((i, k) => (
                        <li key={k}>
                          {issueLabel(i)}
                          {i.detail ? <span className={styles.detail}>{i.detail}</span> : null}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              );
            })}
            <div className={runStyles.row}>
              <Button disabled={!canEdit} onClick={() => setSection(s.id, (cur) => ({ ...cur, sentences: [...cur.sentences, { text: "", evidence_ids: [] }] }))}>
                {t("add_sentence")}
              </Button>
              {s.human ? (
                <Button disabled={!canEdit} onClick={() => setSections(sections.filter((c) => c.id !== s.id))}>
                  {t("delete_paragraph")}
                </Button>
              ) : null}
            </div>
          </div>
        );
      })}
      <Button
        disabled={!canEdit}
        onClick={() => {
          setSections([...sections, { id: nextId, key: `p${sections.length}`, title: `p${sections.length}`, human: true, sentences: [{ text: "", evidence_ids: [] }] }]);
          setNextId(nextId + 1);
        }}
      >
        {t("add_paragraph")}
      </Button>
      <div className={styles.footer}>
        <Link className={runStyles.link} href={`/runs/${run.id}/review/decide`}>
          {t("back")}
        </Link>
      </div>
    </section>
  );
}

export function ReportEditScreen({ rid }: { rid: string }) {
  const { session } = useSession();
  const run = useQuery({ queryKey: ["run", rid], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }) });
  const open = run.data?.status === "waiting_publish";
  const draft = useQuery({
    queryKey: ["report-draft", rid],
    enabled: run.data !== undefined && (open || run.data.status === "published"),
    queryFn: () => api.get("/v1/runs/{rid}/report-draft", { params: { rid } }),
  });
  const [savedVersion, setSavedVersion] = useState<number | null>(null);
  const reviewer = hasRole(session?.user.role, "reviewer");
  const canEdit = reviewer && open;
  const content = (
    <>
      {run.isPending ? <p role="status">{t("loading")}</p> : null}
      {run.isError || draft.isError ? (
        <p role="alert" className={runStyles.error}>
          {draft.isError ? errorText(draft.error, t("load_error")) : t("run_error")}
        </p>
      ) : null}
      {run.data && !open ? <p className={runStyles.warn}>{t("not_waiting")}</p> : null}
      {run.data && !reviewer ? <p className={runStyles.notice}>{t("readonly")}</p> : null}
      {savedVersion !== null ? <p role="status">{fill(t("saved"), { n: savedVersion })}</p> : null}
      {run.data && draft.data ? <Editor key={`${draft.data.version}`} run={run.data} draft={draft.data} canEdit={canEdit} onSaved={setSavedVersion} /> : null}
    </>
  );
  return run.data ? (
    <RunFrame run={run.data} current="decide">
      {content}
    </RunFrame>
  ) : (
    <div className={runStyles.page}>{content}</div>
  );
}
