"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import type { components } from "@covlens/contracts";
import { Badge, Button } from "../../../../components/ui";
import { labelFor } from "../../../../components/ui/labels";
import { ApiError, api } from "../../../../lib/api";
import { useSession } from "../../../../lib/auth";
import { fill } from "../../../../lib/format";
import { hasRole } from "../../../../lib/roles";
import styles from "../runs.module.css";

type RunRequest = components["schemas"]["RunRequest"];
type RunMode = components["schemas"]["RunMode"];
type RunPreviewResponse = components["schemas"]["RunPreviewResponse"];
type RunDetail = components["schemas"]["RunDetail"];

const t = (key: string) => labelFor("run_intake", key);
const MODES: readonly RunMode[] = ["public", "mock"];

type Form = { projectId: string; start: string; end: string; tz: string; reference: string; mode: RunMode; applyMockDefaults: boolean };

function toRequest(f: Form): RunRequest {
  return {
    project_id: f.projectId,
    period: { start: f.start, end: f.end, tz: f.tz },
    reference_date: f.reference,
    mode: f.mode,
    // The option only exists for mock runs (03 §2.2), so a public run never sends it as true.
    apply_mock_defaults: f.mode === "mock" && f.applyMockDefaults,
  };
}

function roleLabel(code: string): string {
  try {
    return labelFor("document_role", code);
  } catch {
    return code;
  }
}

function errorText(error: Error): string {
  return error instanceof ApiError ? error.message : labelFor("projects", "load_error");
}

function SidePanel({ form, projectName, onFix }: { form: Form; projectName: string; onFix?: () => void }) {
  return (
    <aside className={styles.side} aria-label={t("side_title")}>
      <div className={styles.head}>
        <h2>{t("side_title")}</h2>
        {onFix ? (
          <button type="button" className={styles.link} onClick={onFix}>
            {t("fix")}
          </button>
        ) : null}
      </div>
      <dl>
        <dt>{t("side_project")}</dt>
        <dd>{projectName}</dd>
        <dt>{t("side_period")}</dt>
        <dd>{form.start !== "" && form.end !== "" ? `${form.start} ~ ${form.end}` : "-"}</dd>
        <dt>{t("side_reference")}</dt>
        <dd>{form.reference === "" ? "-" : form.reference}</dd>
        <dt>{t("side_mode")}</dt>
        <dd>{labelFor("run_mode", form.mode)}</dd>
      </dl>
      {form.mode === "mock" ? <Badge flag="mock" /> : null}
    </aside>
  );
}

function PreviewView({ preview, pid }: { preview: RunPreviewResponse; pid: string }) {
  return (
    <>
      {preview.inputs.length > 0 ? (
        <section aria-label={t("inputs_title")}>
          <h3>{t("inputs_title")}</h3>
          <table>
            <thead>
              <tr>
                <th scope="col">{t("col_role")}</th>
                <th scope="col">{t("col_title")}</th>
                <th scope="col">{t("col_version")}</th>
                <th scope="col">{t("col_sha")}</th>
              </tr>
            </thead>
            <tbody>
              {preview.inputs.map((i) => (
                <tr key={`${i.role}-${i.sha256}`}>
                  <td>{roleLabel(i.role)}</td>
                  <td>
                    {i.title} {i.is_mock ? <Badge flag="mock" /> : null}
                  </td>
                  <td>{i.version_label}</td>
                  <td>{i.sha256.slice(0, 8)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
      {preview.exclusions.length > 0 ? (
        <section aria-label={t("exclusions_title")} className={styles.notice}>
          <h3>{t("exclusions_title")}</h3>
          <ul className={styles.list}>
            {preview.exclusions.map((x) => (
              <li key={`${x.title}-${x.version_label ?? ""}-${x.reason}`}>
                {x.title} {x.version_label ?? ""} · {labelFor("exclusion_reason", x.reason)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {preview.version_conflicts.length > 0 ? (
        <section aria-label={t("conflict_title")} className={styles.warn} role="alert">
          <h3>{t("conflict_title")}</h3>
          <ul className={styles.list}>
            {preview.version_conflicts.map((c) => (
              <li key={c.role}>
                {roleLabel(c.role)} · {fill(t("conflict_note"), { count: c.candidate_version_ids.length })}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {preview.missing.length > 0 && preview.inputs.length > 0 ? (
        <section aria-label={t("missing_title")} className={styles.warn}>
          <h3>{t("missing_title")}</h3>
          <p>{t("missing_note")}</p>
          <ul className={styles.list}>
            {preview.missing.map((m) => (
              <li key={m}>{roleLabel(m)}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {preview.warnings.length > 0 ? (
        <section aria-label={t("warnings_title")} className={styles.notice}>
          <h3>{t("warnings_title")}</h3>
          <ul className={styles.list}>
            {preview.warnings.map((w) => (
              <li key={w.code}>{w.message}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {preview.inputs.length === 0 ? (
        // Capture 68: nothing selectable, so the only way forward is registering documents.
        <section className={styles.bad} aria-label={t("no_data_title")}>
          <h3>{t("no_data_title")}</h3>
          <p>{t("no_data_body")}</p>
          <Link className={styles.link} href={`/projects/${pid}/documents`}>
            {t("go_documents")}
          </Link>
        </section>
      ) : null}
    </>
  );
}

export function IntakeScreen() {
  const router = useRouter();
  const search = useSearchParams();
  const { session } = useSession();
  const canSubmit = hasRole(session?.user.role, "operator");
  const [form, setForm] = useState<Form>({
    projectId: search.get("project_id") ?? "",
    start: "",
    end: "",
    tz: "UTC",
    reference: "",
    mode: "public",
    applyMockDefaults: false,
  });
  const [step, setStep] = useState<1 | 2>(1);
  const [preview, setPreview] = useState<RunPreviewResponse | null>(null);
  const [existing, setExisting] = useState<RunDetail | null>(null);

  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api.get("/v1/projects") });
  const projectName = projects.data?.items.find((p) => p.id === form.projectId)?.name ?? "";

  const previewMutation = useMutation({
    mutationFn: () => api.post("/v1/runs:preview", { body: toRequest(form) }),
    onSuccess: (data) => {
      setPreview(data);
      setStep(2);
    },
  });
  const submitMutation = useMutation({
    mutationFn: () => api.post("/v1/runs", { body: toRequest(form) }),
    onSuccess: (data) => {
      if (data.existing) setExisting(data.run);
      else router.push(`/runs/${data.run.id}/progress`);
    },
  });

  const set = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));
  const periodInvalid = form.start !== "" && form.end !== "" && form.start > form.end;
  const step1Ready = form.projectId !== "" && form.start !== "" && form.end !== "" && form.reference !== "" && form.tz.trim() !== "" && !periodInvalid;

  return (
    <div className={styles.page}>
      <section className={styles.panel}>
        <div className={styles.head}>
          <h1 className={styles.title}>{t("title")}</h1>
          <ol className={styles.steps} aria-label={t("title")}>
            <li className={step === 1 ? styles.stepOn : styles.stepOff} aria-current={step === 1 ? "step" : undefined}>
              <span className={styles.stepNum} aria-hidden="true">
                1
              </span>
              {t("step1")}
            </li>
            <li className={step === 2 ? styles.stepOn : styles.stepOff} aria-current={step === 2 ? "step" : undefined}>
              <span className={styles.stepNum} aria-hidden="true">
                2
              </span>
              {t("step2")}
            </li>
          </ol>
        </div>
        <div className={styles.layout}>
          <div>
            {step === 1 ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (step1Ready) previewMutation.mutate();
                }}
              >
                <label className={styles.field}>
                  {t("field_project")}
                  <select value={form.projectId} onChange={(e) => set({ projectId: e.target.value })}>
                    <option value="">{t("project_placeholder")}</option>
                    {projects.data?.items.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <div className={styles.grid3}>
                  <label className={styles.field}>
                    {t("field_period_start")}
                    <input type="date" value={form.start} onChange={(e) => set({ start: e.target.value })} />
                  </label>
                  <label className={styles.field}>
                    {t("field_period_end")}
                    <input type="date" value={form.end} onChange={(e) => set({ end: e.target.value })} />
                  </label>
                  <label className={styles.field}>
                    {t("field_tz")}
                    <input type="text" value={form.tz} onChange={(e) => set({ tz: e.target.value })} />
                  </label>
                </div>
                {periodInvalid ? (
                  <p role="alert" className={styles.error}>
                    {t("invalid_period")}
                  </p>
                ) : null}
                <label className={styles.field}>
                  {t("field_reference_date")}
                  <input type="date" value={form.reference} onChange={(e) => set({ reference: e.target.value })} />
                </label>
                <fieldset className={`${styles.field} ${styles.fieldset}`}>
                  <legend>{t("field_mode")}</legend>
                  <div className={styles.segment}>
                    {MODES.map((m) => (
                      <label key={m} className={form.mode === m ? styles.segmentOn : undefined}>
                        <input
                          type="radio"
                          name="mode"
                          checked={form.mode === m}
                          onChange={() => set({ mode: m, applyMockDefaults: m === "mock" ? form.applyMockDefaults : false })}
                        />{" "}
                        {labelFor("run_mode", m)}
                      </label>
                    ))}
                  </div>
                </fieldset>
                {form.mode === "mock" ? (
                  <div className={styles.notice}>
                    <label>
                      <input type="checkbox" checked={form.applyMockDefaults} onChange={(e) => set({ applyMockDefaults: e.target.checked })} /> {t("mock_defaults")}
                    </label>
                    <p className={styles.help}>{t("mock_defaults_help")}</p>
                  </div>
                ) : null}
                {previewMutation.isError ? (
                  <p role="alert" className={styles.error}>
                    {errorText(previewMutation.error)}
                  </p>
                ) : null}
                <div className={styles.footer}>
                  <Link className={styles.ghost} href="/projects">
                    <span aria-hidden="true">‹</span> {t("back")}
                  </Link>
                  <Button kind="primary" type="submit" disabled={!step1Ready || previewMutation.isPending}>
                    {previewMutation.isPending ? t("checking") : t("next")}
                  </Button>
                </div>
              </form>
            ) : (
              <div>
                {preview ? <PreviewView preview={preview} pid={form.projectId} /> : null}
                {existing ? (
                  <div className={styles.notice} role="status">
                    <strong>{t("existing_title")}</strong>{" "}
                    <Link className={styles.link} href={`/runs/${existing.id}/progress`}>
                      {t("existing_open")} ({existing.run_no})
                    </Link>
                  </div>
                ) : null}
                {submitMutation.isError ? (
                  <p role="alert" className={styles.error}>
                    {errorText(submitMutation.error)}
                  </p>
                ) : null}
                {!canSubmit ? <p className={styles.muted}>{t("forbidden_reason")}</p> : null}
                <div className={styles.footer}>
                  <Button onClick={() => setStep(1)}>{t("prev")}</Button>
                  <Button
                    kind="primary"
                    disabled={!canSubmit || !preview || preview.inputs.length === 0 || submitMutation.isPending}
                    title={canSubmit ? undefined : t("forbidden_reason")}
                    onClick={() => submitMutation.mutate()}
                  >
                    {submitMutation.isPending ? t("submitting") : t("submit")}
                  </Button>
                </div>
              </div>
            )}
          </div>
          <SidePanel form={form} projectName={projectName} onFix={step === 2 ? () => setStep(1) : undefined} />
        </div>
      </section>
    </div>
  );
}
