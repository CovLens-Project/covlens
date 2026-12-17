"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import type { components } from "@covlens/contracts";
import { Button } from "../../../../components/ui";
import { labelFor } from "../../../../components/ui/labels";
import { ApiError, api } from "../../../../lib/api";
import { useSession } from "../../../../lib/auth";
import { fill } from "../../../../lib/format";
import { hasRole } from "../../../../lib/roles";
import styles from "../runs.module.css";

type RunRequest = components["schemas"]["RunRequest"];
type RunPreviewResponse = components["schemas"]["RunPreviewResponse"];
type RunDetail = components["schemas"]["RunDetail"];
type CheckReason = components["schemas"]["CheckReason"];
const REASONS: readonly CheckReason[] = [
  "quarter_close",
  "new_diligence",
  "document_revision",
  "model_change",
  "correction",
];

const t = (key: string) => labelFor("run_intake", key);

type Form = {
  projectId: string;
  start: string;
  end: string;
  tz: string;
  reference: string;
  reason: CheckReason | "";
};

function toRequest(f: Form): RunRequest {
  return {
    project_id: f.projectId,
    period: { start: f.start, end: f.end, tz: f.tz },
    reference_date: f.reference,
    ...(f.reason === "" ? {} : { reason: f.reason }),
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
  return error instanceof ApiError
    ? error.message
    : labelFor("projects", "load_error");
}

function SidePanel({
  form,
  projectName,
  periodLabel,
  sameCount,
  onFix,
  ready,
}: {
  form: Form;
  projectName: string;
  periodLabel?: string;
  sameCount?: number;
  onFix?: () => void;
  ready: boolean;
}) {
  return (
    <aside className={styles.ikSum} aria-label={t("side_title")}>
      <h2>
        {t("side_title")}
        {onFix ? (
          <button type="button" className={styles.link} onClick={onFix}>
            {t("fix")}
          </button>
        ) : null}
      </h2>
      <dl>
        <dt>{t("side_project")}</dt>
        <dd>{projectName === "" ? "-" : projectName}</dd>
        {periodLabel ? (
          <>
            <dt>{t("field_period")}</dt>
            <dd>{periodLabel}</dd>
          </>
        ) : null}
        <dt>{t("side_period")}</dt>
        <dd>
          {form.start !== "" && form.end !== ""
            ? `${form.start} ~ ${form.end}`
            : "-"}
        </dd>
        <dt>{t("side_reference")}</dt>
        <dd>{form.reference === "" ? "-" : form.reference}</dd>
        {form.reason !== "" ? (
          <>
            <dt>{t("side_reason")}</dt>
            <dd>{labelFor("check_reason", form.reason)}</dd>
          </>
        ) : null}
      </dl>
      {ready ? <p className={styles.ikOk}>✓ {t("ready")}</p> : null}
      {!ready && sameCount !== undefined ? (
        <p className={sameCount === 0 ? styles.ikOk : styles.ikNote}>
          {sameCount === 0
            ? `✓ ${t("no_same")}`
            : fill(t("same_exists"), { count: sameCount })}
        </p>
      ) : null}
    </aside>
  );
}

function PreviewView({
  preview,
  pid,
}: {
  preview: RunPreviewResponse;
  pid: string;
}) {
  return (
    <>
      {preview.inputs.length > 0 ? (
        <section aria-label={t("inputs_title")}>
          <h3 className={styles.visuallyHidden}>{t("inputs_title")}</h3>
          <ul className={styles.ikChk}>
            {preview.inputs.map((i) => (
              <li key={`${i.role}-${i.sha256}`}>
                <span className={styles.ikMark} aria-hidden="true">
                  ✓
                </span>
                <b>{roleLabel(i.role)}</b>
                <span className={styles.ikVal}>
                  <span>{i.title}</span>
                  <small>
                    {i.version_label} · {i.sha256.slice(0, 8)}
                  </small>
                </span>
              </li>
            ))}
            {preview.missing.map((m) => (
              <li
                key={`missing-${m}`}
                className={styles.ikMiss}
                data-missing={m}
              >
                <span className={styles.ikMark} aria-hidden="true">
                  ✕
                </span>
                <b>{roleLabel(m)}</b>
                <span className={styles.ikVal}>
                  <span>{t("missing_row")}</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {preview.exclusions.length > 0 ? (
        <section aria-label={t("exclusions_title")} className={styles.notice}>
          <h3>{t("exclusions_title")}</h3>
          <ul className={styles.list}>
            {preview.exclusions.map((x) => (
              <li key={`${x.title}-${x.version_label ?? ""}-${x.reason}`}>
                {x.title} {x.version_label ?? ""} ·{" "}
                {labelFor("exclusion_reason", x.reason)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {preview.version_conflicts.length > 0 ? (
        <section
          aria-label={t("conflict_title")}
          className={styles.warn}
          role="alert"
        >
          <h3>{t("conflict_title")}</h3>
          <ul className={styles.list}>
            {preview.version_conflicts.map((c) => (
              <li key={c.role}>
                {roleLabel(c.role)} ·{" "}
                {fill(t("conflict_note"), {
                  count: c.candidate_version_ids.length,
                })}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {preview.missing.length > 0 && preview.inputs.length > 0 ? (
        <section aria-label={t("missing_title")} className={styles.warn}>
          <h3>{t("missing_title")}</h3>
          <p>{t("missing_note")}</p>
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
    // A due check from the quarterly list arrives with its period filled in.
    start: search.get("start") ?? "",
    end: search.get("end") ?? "",
    tz: "UTC",
    reference: search.get("reference") ?? search.get("end") ?? "",
    reason: "",
  });
  const [step, setStep] = useState<1 | 2>(1);
  const [preview, setPreview] = useState<RunPreviewResponse | null>(null);
  const [existing, setExisting] = useState<RunDetail | null>(null);

  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => api.get("/v1/projects"),
  });
  const due = useQuery({
    queryKey: ["checks-due"],
    queryFn: () => api.get("/v1/checks/due"),
  });
  const runs = useQuery({
    queryKey: ["runs", {}],
    queryFn: () => api.get("/v1/runs"),
  });
  const [editDates, setEditDates] = useState(false);
  const periodOptions = (due.data?.items ?? []).filter(
    (d) => d.project.id === form.projectId,
  );
  const picked = periodOptions.find(
    (d) => d.period.start === form.start && d.period.end === form.end,
  );
  // Without a due period to pick, the dates are typed directly (the prototype's "날짜 수정" opens the same fields).
  const showDates = periodOptions.length === 0 || editDates;
  const sameCount = (runs.data?.items ?? []).filter(
    (r) =>
      r.project.id === form.projectId &&
      r.period.start === form.start &&
      r.period.end === form.end,
  ).length;
  const projectName =
    projects.data?.items.find((p) => p.id === form.projectId)?.name ?? "";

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
  const periodInvalid =
    form.start !== "" && form.end !== "" && form.start > form.end;
  const step1Ready =
    form.projectId !== "" &&
    form.start !== "" &&
    form.end !== "" &&
    form.reference !== "" &&
    form.tz.trim() !== "" &&
    !periodInvalid;

  const ready =
    step === 2 && preview !== null && preview.inputs.length > 0 && canSubmit;
  const stepItem = (n: 1 | 2, label: string) => (
    <li
      className={
        step === n ? styles.ikOn : step > n ? styles.ikDone : undefined
      }
      aria-current={step === n ? "step" : undefined}
    >
      <span aria-hidden="true">{step > n ? "✓" : n}</span>
      {label}
    </li>
  );

  return (
    <div className={styles.page}>
      <section className={styles.panel}>
        <div className={styles.ikHead}>
          <h1 className={styles.panelTitle}>{t("title")}</h1>
          <ol className={styles.ikSteps} aria-label={t("title")}>
            {stepItem(1, t("step1"))}
            <li className={styles.ikLine} aria-hidden="true" />
            {stepItem(2, t("step2"))}
          </ol>
        </div>
        <div className={styles.ikCols}>
          <div>
            {step === 1 ? (
              <form
                id="intake-step1"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (step1Ready) previewMutation.mutate();
                }}
              >
                <label className={styles.ikLabel}>
                  {t("field_project")}
                  <select
                    className={styles.ikSelect}
                    value={form.projectId}
                    onChange={(e) => set({ projectId: e.target.value })}
                  >
                    <option value="">{t("project_placeholder")}</option>
                    {projects.data?.items.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </label>
                <div
                  className={styles.ikGroup}
                  role="group"
                  aria-label={t("field_reason")}
                >
                  <span className={styles.ikLabelText}>
                    {t("field_reason")}
                  </span>
                  <div className={styles.ikSeg}>
                    {REASONS.map((r) => (
                      <button
                        key={r}
                        type="button"
                        aria-pressed={form.reason === r}
                        className={
                          form.reason === r ? styles.ikSegOn : undefined
                        }
                        onClick={() =>
                          set({ reason: form.reason === r ? "" : r })
                        }
                      >
                        {labelFor("check_reason", r)}
                      </button>
                    ))}
                  </div>
                </div>
                <hr className={styles.ikHr} />
                <span className={styles.ikLabelText}>{t("field_period")}</span>
                {periodOptions.length > 0 ? (
                  <select
                    className={styles.ikSelect}
                    aria-label={t("field_period")}
                    value={
                      picked
                        ? `${picked.period.start}|${picked.period.end}`
                        : ""
                    }
                    onChange={(e) => {
                      const [start = "", end = ""] = e.target.value.split("|");
                      set({ start, end, reference: end });
                    }}
                  >
                    <option value="">{t("period_placeholder")}</option>
                    {periodOptions.map((d) => (
                      <option
                        key={`${d.period.start}|${d.period.end}`}
                        value={`${d.period.start}|${d.period.end}`}
                      >
                        {d.period_label}
                      </option>
                    ))}
                  </select>
                ) : null}
                {showDates ? (
                  <div className={styles.grid2}>
                    <label className={styles.field}>
                      {t("field_period_start")}
                      <input
                        type="date"
                        value={form.start}
                        onChange={(e) => set({ start: e.target.value })}
                      />
                    </label>
                    <label className={styles.field}>
                      {t("field_period_end")}
                      <input
                        type="date"
                        value={form.end}
                        onChange={(e) => set({ end: e.target.value })}
                      />
                    </label>
                    <label className={styles.field}>
                      {t("field_reference_date")}
                      <input
                        type="date"
                        value={form.reference}
                        onChange={(e) => set({ reference: e.target.value })}
                      />
                    </label>
                    <label className={styles.field}>
                      {t("field_tz")}
                      <input
                        type="text"
                        value={form.tz}
                        onChange={(e) => set({ tz: e.target.value })}
                      />
                    </label>
                  </div>
                ) : null}
                {form.start !== "" && form.end !== "" && !periodInvalid ? (
                  <div className={styles.ikTimeline}>
                    <div className={styles.ikTrack}>
                      <i />
                      <span>
                        {t("field_reference_date")}{" "}
                        {form.reference === "" ? "-" : form.reference}
                      </span>
                    </div>
                    <div className={styles.ikEnds}>
                      <span>
                        {t("side_period")} <b>{form.start}</b>
                      </span>
                      <span>
                        ~ <b>{form.end}</b>
                      </span>
                    </div>
                  </div>
                ) : null}
                {periodOptions.length > 0 ? (
                  <button
                    type="button"
                    className={styles.link}
                    onClick={() => setEditDates(!editDates)}
                  >
                    {t("edit_dates")}
                  </button>
                ) : null}
                {periodInvalid ? (
                  <p role="alert" className={styles.error}>
                    {t("invalid_period")}
                  </p>
                ) : null}
                {previewMutation.isError ? (
                  <p role="alert" className={styles.error}>
                    {errorText(previewMutation.error)}
                  </p>
                ) : null}
              </form>
            ) : (
              <div>
                {preview ? (
                  <PreviewView preview={preview} pid={form.projectId} />
                ) : null}
                {existing ? (
                  <div className={styles.notice} role="status">
                    <strong>{t("existing_title")}</strong>{" "}
                    <Link
                      className={styles.link}
                      href={`/runs/${existing.id}/progress`}
                    >
                      {t("existing_open")} ({existing.run_no})
                    </Link>
                  </div>
                ) : null}
                {submitMutation.isError ? (
                  <p role="alert" className={styles.error}>
                    {errorText(submitMutation.error)}
                  </p>
                ) : null}
                {!canSubmit ? (
                  <p className={styles.muted}>{t("forbidden_reason")}</p>
                ) : null}
              </div>
            )}
          </div>
          <SidePanel
            form={form}
            projectName={projectName}
            periodLabel={picked?.period_label}
            sameCount={
              step === 1 &&
              form.projectId !== "" &&
              form.start !== "" &&
              form.end !== "" &&
              runs.data
                ? sameCount
                : undefined
            }
            onFix={step === 2 ? () => setStep(1) : undefined}
            ready={ready}
          />
        </div>
        <div className={styles.ikFoot}>
          <Link className={styles.ghost} href="/projects">
            <span aria-hidden="true">‹</span> {t("back")}
          </Link>
          {step === 2 ? (
            <Button onClick={() => setStep(1)}>{t("prev")}</Button>
          ) : null}
          <span className={styles.spacer} />
          {step === 1 ? (
            <Button
              kind="primary"
              type="submit"
              form="intake-step1"
              disabled={!step1Ready || previewMutation.isPending}
            >
              {previewMutation.isPending ? (
                t("checking")
              ) : (
                <>
                  {t("next")} <span aria-hidden="true">→</span>
                </>
              )}
            </Button>
          ) : (
            <Button
              kind="primary"
              disabled={
                !canSubmit ||
                !preview ||
                preview.inputs.length === 0 ||
                submitMutation.isPending
              }
              title={canSubmit ? undefined : t("forbidden_reason")}
              onClick={() => submitMutation.mutate()}
            >
              {submitMutation.isPending ? t("submitting") : t("submit")}
            </Button>
          )}
        </div>
      </section>
    </div>
  );
}
