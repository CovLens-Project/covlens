"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import type { components } from "@covlens/contracts";
import { Dialog } from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { api } from "../../../../../../lib/api";
import { errorText } from "../../../../../../lib/errors";
import { fill } from "../../../../../../lib/format";
import styles from "../../../projects.module.css";

type DocumentDetail = components["schemas"]["DocumentDetail"];
type DocumentVersionOut = components["schemas"]["DocumentVersionOut"];

const d = (key: string) => labelFor("documents", key);

// Screen 61. The last version takes its document along, so the screen goes back to the list.
export function DeleteVersionDialog({ pid, doc, version, onClose }: { pid: string; doc: DocumentDetail; version: DocumentVersionOut; onClose: () => void }) {
  const client = useQueryClient();
  const router = useRouter();
  const isLast = doc.versions.length === 1;
  const remove = useMutation({
    mutationFn: () => api.delete("/v1/document-versions/{vid}", { params: { vid: version.id } }),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ["documents", pid] }),
        client.invalidateQueries({ queryKey: ["project", pid] }),
        isLast ? Promise.resolve() : client.invalidateQueries({ queryKey: ["document", doc.id] }),
      ]);
      if (isLast) router.push(`/projects/${pid}/documents`);
      else onClose();
    },
  });
  return (
    <Dialog
      open
      title={d("delete_title")}
      confirmLabel={d("delete_confirm")}
      cancelLabel={d("cancel")}
      onConfirm={() => remove.mutate()}
      onCancel={onClose}
      confirmDisabled={remove.isPending}
    >
      <p>{fill(d("delete_body"), { label: `${doc.title} ${version.version_label}` })}</p>
      {isLast ? <p className={styles.error}>{d("delete_last")}</p> : null}
      {remove.isError ? (
        <p role="alert" className={styles.error}>
          {errorText(remove.error, d("delete_error"))}
        </p>
      ) : null}
    </Dialog>
  );
}
