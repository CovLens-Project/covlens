"use client";

import { LABELS_KO, type DocumentRole } from "@covlens/contracts";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { Dialog } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { fill, folderName } from "../../../../../lib/format";
import { POLL_INTERVAL_MS } from "../../../../../lib/polling";
import styles from "../../projects.module.css";
import { putFile } from "./upload";

const t = (key: string) => labelFor("upload", key);
const LANGUAGES = ["en", "es", "ko"] as const;
// The folders every asset has (seed and 03 §4.1); others are folders a person made earlier.
const STANDARD_FOLDERS = ["contract_regulatory", "financial_model", "operating_actuals", "technical_dd"] as const;
const NEW_FOLDER = "__new__";
// Where a document of each role usually goes, so picking the role fills the folder (still changeable).
const ROLE_FOLDER: Readonly<Record<string, string>> = {
  contract: "contract_regulatory",
  license: "contract_regulatory",
  approval: "contract_regulatory",
  notice: "contract_regulatory",
  signed_terms: "contract_regulatory",
  reference: "contract_regulatory",
  model: "financial_model",
  regulatory_model: "financial_model",
  actuals: "operating_actuals",
};

// Stored folder codes ("contract_regulatory") are picked by their Korean names; a new folder is typed.
export function folderOptions(existing: readonly string[]): string[] {
  return [...new Set([...STANDARD_FOLDERS, ...existing])];
}

type Phase = "form" | "uploading" | "registering" | "processing" | "done" | "failed";

type Form = {
  file: File | null;
  role: DocumentRole | "";
  folder: string;
  title: string;
  versionLabel: string;
  validFrom: string;
  validTo: string;
  language: string;
  redistributable: boolean;
  note: string;
};

const EMPTY: Form = {
  file: null,
  role: "",
  folder: "",
  title: "",
  versionLabel: "",
  validFrom: "",
  validTo: "",
  language: "en",
  redistributable: false,
  note: "",
};

export function isFormValid(f: Form): boolean {
  return f.file !== null && f.file.size > 0 && f.role !== "" && f.folder.trim() !== "" && f.title.trim() !== "" && f.versionLabel.trim() !== "" && f.language !== "";
}

function Field({ label, required, children }: { label: string; required?: boolean; children: ReactNode }) {
  return (
    <label className={styles.field}>
      {label}
      {required ? <span className={styles.req}>{t("required")}</span> : null}
      {children}
    </label>
  );
}

export function UploadDialog({ pid, folders, onClose }: { pid: string; folders: readonly string[]; onClose: () => void }) {
  const client = useQueryClient();
  const [form, setForm] = useState<Form>(EMPTY);
  const [phase, setPhase] = useState<Phase>("form");
  const [percent, setPercent] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [target, setTarget] = useState<{ did: string; vid: string } | null>(null);
  const [typing, setTyping] = useState(false);
  const options = folderOptions(folders);
  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));

  const detail = useQuery({
    queryKey: ["document", target?.did],
    enabled: target !== null && phase === "processing",
    queryFn: () => api.get("/v1/documents/{did}", { params: { did: target?.did ?? "" } }),
    refetchInterval: (q) => {
      const v = q.state.data?.versions.find((x) => x.id === target?.vid);
      return v?.ingest_status === "done" || v?.ingest_status === "failed" ? false : POLL_INTERVAL_MS;
    },
  });
  const version = detail.data?.versions.find((v) => v.id === target?.vid);
  const status = version?.ingest_status;

  useEffect(() => {
    if (phase !== "processing") return;
    if (status === "done") {
      setPhase("done");
      void client.invalidateQueries({ queryKey: ["documents", pid] });
      void client.invalidateQueries({ queryKey: ["project", pid] });
    } else if (status === "failed") {
      setPhase("failed");
    }
  }, [status, phase, client, pid]);

  async function submit() {
    const file = form.file;
    if (file === null || form.role === "" || !isFormValid(form)) return;
    setError(null);
    setPercent(0);
    setPhase("uploading");
    let step = t("err_upload_url");
    try {
      const upload = await api.post("/v1/uploads", {
        body: { project_id: pid, filename: file.name, size: file.size, mime: file.type || "application/octet-stream" },
      });
      step = t("err_put");
      await putFile(upload.url, upload.headers, file, setPercent);
      step = t("err_register");
      setPhase("registering");
      const registered = await api.post("/v1/projects/{pid}/documents", {
        params: { pid },
        body: {
          upload_id: upload.upload_id,
          role: form.role,
          folder: form.folder.trim(),
          title: form.title.trim(),
          version_label: form.versionLabel.trim(),
          valid_from: form.validFrom === "" ? null : form.validFrom,
          valid_to: form.validTo === "" ? null : form.validTo,
          language: form.language,
          // One upload flow: no mock/real choice on screen (product decision 2026-12-16).
          is_mock: false,
          redistributable: form.redistributable,
          note: form.note.trim() === "" ? null : form.note.trim(),
        },
      });
      setTarget({ did: registered.document_id, vid: registered.id });
      setPhase("processing");
    } catch (e) {
      // Server messages (422 included) are shown as received; other failures get the step's label.
      setError(e instanceof ApiError ? `${step} ${e.message}` : step);
      setPhase("form");
    }
  }

  const failures = (detail.data?.ingest_failures ?? []).filter((f) => f.version_id === target?.vid);

  return (
    <Dialog
      open
      title={t("title")}
      confirmLabel={t("submit")}
      cancelLabel={t("close")}
      onConfirm={() => void submit()}
      onCancel={onClose}
      confirmDisabled={phase !== "form" || !isFormValid(form)}
    >
      <label className={styles.drop}>
        <strong>{t("pick_file")}</strong>
        <span className={styles.muted}> {t("file_hint")}</span>
        <input type="file" aria-label={t("pick_file")} disabled={phase !== "form"} onChange={(e) => set("file", e.target.files?.[0] ?? null)} />
      </label>
      <p className={styles.muted}>{form.file ? form.file.name : t("no_file")}</p>
      <fieldset disabled={phase !== "form"} style={{ border: 0, padding: 0, margin: 0 }}>
        <div className={styles.grid2}>
          <Field label={t("folder")} required>
            <select
              value={typing ? NEW_FOLDER : form.folder}
              onChange={(e) => {
                const next = e.target.value;
                setTyping(next === NEW_FOLDER);
                set("folder", next === NEW_FOLDER ? "" : next);
              }}
            >
              <option value="">{t("folder_placeholder")}</option>
              {options.map((f) => (
                <option key={f} value={f}>
                  {folderName(f)}
                </option>
              ))}
              <option value={NEW_FOLDER}>{t("folder_new")}</option>
            </select>
            {typing ? <input aria-label={t("folder_new_name")} placeholder={t("folder_new_name")} value={form.folder} onChange={(e) => set("folder", e.target.value)} /> : null}
          </Field>
          <Field label={t("role")} required>
            <select
              value={form.role}
              onChange={(e) => {
                const role = e.target.value as DocumentRole | "";
                set("role", role);
                if (form.folder === "" && !typing && ROLE_FOLDER[role]) set("folder", ROLE_FOLDER[role]);
              }}
            >
              <option value="">{t("role_placeholder")}</option>
              {Object.entries(LABELS_KO.document_role).map(([code, text]) => (
                <option key={code} value={code}>
                  {text}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t("doc_title")} required>
            <input value={form.title} onChange={(e) => set("title", e.target.value)} />
          </Field>
          <Field label={t("version_label")} required>
            <input value={form.versionLabel} onChange={(e) => set("versionLabel", e.target.value)} />
          </Field>
          <Field label={t("valid_from")}>
            <input type="date" value={form.validFrom} onChange={(e) => set("validFrom", e.target.value)} />
          </Field>
          <Field label={t("valid_to")}>
            <input type="date" value={form.validTo} onChange={(e) => set("validTo", e.target.value)} />
          </Field>
          <Field label={t("language")} required>
            <select value={form.language} onChange={(e) => set("language", e.target.value)}>
              {LANGUAGES.map((code) => (
                <option key={code} value={code}>
                  {t(`lang_${code}`)}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <label className={styles.field}>
          <input type="checkbox" checked={form.redistributable} onChange={(e) => set("redistributable", e.target.checked)} /> {t("redistributable")}
        </label>
        <Field label={t("note")}>
          <textarea value={form.note} onChange={(e) => set("note", e.target.value)} />
        </Field>
      </fieldset>
      {phase === "uploading" ? (
        <div role="status">
          {fill(t("step_uploading"), { percent })}
          <progress className={styles.progress} max={100} value={percent} />
        </div>
      ) : null}
      {phase === "registering" ? <p role="status">{t("step_registering")}</p> : null}
      {phase === "processing" ? (
        <p role="status">
          {t("step_processing")} · {status ? labelFor("ingest_status", status) : labelFor("ingest_status", "queued")}
        </p>
      ) : null}
      {phase === "done" ? <p role="status">{t("step_done")}</p> : null}
      {phase === "failed" ? (
        <div role="alert" className={styles.error}>
          <p>{t("err_ingest")}</p>
          <ul>
            {failures.map((f) => (
              <li key={`${f.version_id}-${f.message}`}>
                {f.message} · {fill(labelFor("documents", "attempts"), { count: f.attempts })}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {error !== null ? (
        <p role="alert" className={styles.error}>
          {error} {t("retry_hint")}
        </p>
      ) : null}
    </Dialog>
  );
}
