"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { components } from "@covlens/contracts";
import { Button, Dialog } from "../../../../../components/ui";
import { api } from "../../../../../lib/api";
import { errorText } from "../../../../../lib/errors";
import runStyles from "../../runs.module.css";
import styles from "./review.module.css";
import { t } from "./format";

type RunDetail = components["schemas"]["RunDetail"];

// D-57: end a run at the publish gate or the supplement stop without issuing anything. Shown to reviewers only.
export function RejectRun({ run, canReject }: { run: RunDetail; canReject: boolean }) {
  const qc = useQueryClient();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const reject = useMutation({
    mutationFn: () => api.post("/v1/runs/{rid}:reject", { params: { rid: run.id }, body: { reason: reason.trim() } }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["run", run.id] });
      setOpen(false);
      router.push(`/runs/${run.id}/progress`);
    },
    // A 409 means the run already moved on; reload it so the page shows the real state behind the message.
    onError: () => qc.invalidateQueries({ queryKey: ["run", run.id] }),
  });
  if (!canReject) return null;
  const close = () => {
    setOpen(false);
    setReason("");
    reject.reset();
  };
  return (
    <>
      <div className={styles.rejectRow}>
        <Button size="sm" onClick={() => setOpen(true)}>
          {t("reject_open")}
        </Button>
      </div>
      <Dialog open={open} title={t("reject_title")} confirmLabel={t("reject_submit")} cancelLabel={t("confirm_cancel")} confirmDisabled={reason.trim() === "" || reject.isPending} onCancel={close} onConfirm={() => reject.mutate()}>
        <p className={runStyles.warn}>{t("reject_warn")}</p>
        <textarea className={styles.memo} aria-label={t("reject_reason")} placeholder={t("reject_reason_ph")} value={reason} onChange={(e) => setReason(e.target.value)} />
        {reject.isError ? (
          <p role="alert" className={runStyles.error}>
            {errorText(reject.error, t("reject_error"))}
          </p>
        ) : null}
      </Dialog>
    </>
  );
}
