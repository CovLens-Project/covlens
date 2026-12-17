"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { components } from "@covlens/contracts";
import { Dialog } from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { api } from "../../../../../../lib/api";
import { errorText } from "../../../../../../lib/errors";
import { fill } from "../../../../../../lib/format";
import styles from "../../../projects.module.css";

type DocumentDetail = components["schemas"]["DocumentDetail"];
type DocumentVersionOut = components["schemas"]["DocumentVersionOut"];
type DocumentUpdate = components["schemas"]["DocumentUpdate"];
type DocumentVersionUpdate = components["schemas"]["DocumentVersionUpdate"];

const d = (key: string) => labelFor("documents", key);

// Screen 11. Only the changed fields are sent (the API treats a missing field as "keep").
// The contract lets a document change its title and folder only; the role stays as uploaded.
export function EditDialog({ pid, doc, version, onClose }: { pid: string; doc: DocumentDetail; version: DocumentVersionOut | undefined; onClose: () => void }) {
  const client = useQueryClient();
  const [title, setTitle] = useState(doc.title);
  const [folder, setFolder] = useState(doc.folder);
  const [validFrom, setValidFrom] = useState(version?.valid_from ?? "");
  const [validTo, setValidTo] = useState(version?.valid_to ?? "");
  const [note, setNote] = useState(version?.note ?? "");

  const save = useMutation({
    mutationFn: async () => {
      const docBody: DocumentUpdate = {};
      if (title.trim() !== doc.title) docBody.title = title.trim();
      if (folder.trim() !== doc.folder) docBody.folder = folder.trim();
      const verBody: DocumentVersionUpdate = {};
      if (version) {
        if (validFrom !== (version.valid_from ?? "")) verBody.valid_from = validFrom === "" ? null : validFrom;
        if (validTo !== (version.valid_to ?? "")) verBody.valid_to = validTo === "" ? null : validTo;
        if (note !== (version.note ?? "")) verBody.note = note.trim() === "" ? null : note.trim();
      }
      if (Object.keys(docBody).length > 0) await api.patch("/v1/documents/{did}", { params: { did: doc.id }, body: docBody });
      if (version && Object.keys(verBody).length > 0) await api.patch("/v1/document-versions/{vid}", { params: { vid: version.id }, body: verBody });
    },
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ["document", doc.id] }),
        client.invalidateQueries({ queryKey: ["documents", pid] }),
      ]);
      onClose();
    },
  });

  return (
    <Dialog
      open
      title={`${d("edit_doc_title")} · ${doc.title}`}
      confirmLabel={d("save")}
      cancelLabel={d("cancel")}
      onConfirm={() => save.mutate()}
      onCancel={onClose}
      confirmDisabled={title.trim() === "" || save.isPending}
    >
      <label className={styles.field}>
        {d("f_title")}
        <input value={title} onChange={(e) => setTitle(e.target.value)} aria-invalid={title.trim() === ""} />
      </label>
      {title.trim() === "" ? <p className={styles.error}>{d("title_required")}</p> : null}
      <label className={styles.field}>
        {d("f_folder")}
        <input value={folder} onChange={(e) => setFolder(e.target.value)} />
      </label>
      {version ? (
        <fieldset style={{ border: 0, padding: 0, margin: 0 }}>
          <legend>
            <strong>{fill(d("version_group"), { label: version.version_label })}</strong>
          </legend>
          <div className={styles.grid2}>
            <label className={styles.field}>
              {d("f_valid_from")}
              <input type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
            </label>
            <label className={styles.field}>
              {d("f_valid_to")}
              <input type="date" value={validTo} onChange={(e) => setValidTo(e.target.value)} />
            </label>
          </div>
          <label className={styles.field}>
            {d("f_note")}
            <textarea value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
        </fieldset>
      ) : null}
      {save.isError ? (
        <p role="alert" className={styles.error}>
          {errorText(save.error, d("save_error"))}
        </p>
      ) : null}
    </Dialog>
  );
}
