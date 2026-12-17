"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { labelFor } from "../../../components/ui/labels";
import { api } from "../../../lib/api";
import { errorText } from "../../../lib/errors";
import styles from "./runs.module.css";

const p = (key: string) => labelFor("run_progress", key);

// A failed run continues from its last checkpoint (D-48). Refetching the run restarts the progress polling, which only runs while queued or running.
export function RetryRun({ rid }: { rid: string }) {
  const client = useQueryClient();
  const retry = useMutation({
    mutationFn: () => api.post("/v1/runs/{rid}:retry", { params: { rid } }),
    onSuccess: async () => {
      await Promise.all([client.invalidateQueries({ queryKey: ["run", rid] }), client.invalidateQueries({ queryKey: ["runs"] })]);
    },
  });
  return (
    <span>
      <button type="button" className={styles.primary} disabled={retry.isPending} onClick={() => retry.mutate()}>
        {retry.isPending ? p("retrying") : p("retry")}
      </button>
      {retry.isError ? (
        <span role="alert" className={styles.error}>
          {errorText(retry.error, p("retry_error"))}
        </span>
      ) : null}
    </span>
  );
}
