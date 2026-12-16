"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import type { Flag, components } from "@covlens/contracts";
import { Badge, Button, FlagBadges } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { useSession } from "../../../../../lib/auth";
import { fill } from "../../../../../lib/format";
import { hasRole } from "../../../../../lib/roles";
import { RunFrame } from "../../RunFrame";
import runStyles from "../../runs.module.css";
import styles from "./review.module.css";
import { t } from "./format";

type ChecklistItem = components["schemas"]["ChecklistItem"];
type FindingRow = components["schemas"]["FindingRow"];

function Item({ rid, item, row, canReview, editable }: { rid: string; item: ChecklistItem; row: FindingRow | undefined; canReview: boolean; editable: boolean }) {
  const qc = useQueryClient();
  const [note, setNote] = useState(item.note ?? "");
  const [disagreeing, setDisagreeing] = useState(false);
  const save = useMutation({
    mutationFn: (status: "agreed" | "disagreed") =>
      api.put("/v1/runs/{rid}/checklist/{fid}", {
        params: { rid, fid: item.finding_id },
        // The contract needs a note for both outcomes (05 §2.5); only a disagreement makes the reviewer write one.
        body: { status, note: status === "disagreed" ? note.trim() : note.trim() === "" ? t("agreed_default_note") : note.trim() },
      }),
    onSuccess: () => {
      setDisagreeing(false);
      return qc.invalidateQueries({ queryKey: ["checklist", rid] });
    },
  });
  const memoEmpty = note.trim() === "";
  const flags: Flag[] = row ? [...row.flags] : [];
  const disabled = !canReview || !editable || save.isPending;
  return (
    <li className={`${styles.item} ${item.status === "disagreed" ? styles.itemDisagreed : ""}`} data-item={item.item_key} data-status={item.status}>
      <div className={styles.itemHead}>
        <h3 className={styles.itemTitle}>{item.title}</h3>
        <span className={styles.badges}>
          {row ? <Badge verdict={row.verdict} /> : null}
          <FlagBadges flags={flags} />
          <strong>{labelFor("checklist_status", item.status)}</strong>
        </span>
      </div>
      {row && row.reason_codes.length > 0 ? (
        <p className={runStyles.muted}>
          {t("reasons_label")}: {row.reason_codes.map((c) => labelFor("reason_code", c)).join(" · ")}
        </p>
      ) : null}
      {item.note !== null && item.note !== undefined && !disagreeing ? (
        <p>
          {t("memo_label")}: {item.note}
        </p>
      ) : null}
      <p>
        <Link className={runStyles.link} href={`/runs/${rid}/findings/${item.finding_id}`}>
          {t("detail_link")} →
        </Link>
      </p>
      {disagreeing ? (
        <div>
          <label>
            <span className={styles.hint}>{t("disagree_title")}</span>
            <textarea className={styles.memo} value={note} onChange={(e) => setNote(e.target.value)} aria-label={`${item.title} ${t("memo_label")}`} />
          </label>
          {memoEmpty ? <p className={styles.hint}>{t("memo_required")}</p> : null}
          <div className={styles.actions}>
            <Button onClick={() => setDisagreeing(false)}>{t("disagree_cancel")}</Button>
            <Button kind="primary" disabled={memoEmpty || disabled} onClick={() => save.mutate("disagreed")}>
              {t("disagree_submit")}
            </Button>
          </div>
        </div>
      ) : (
        <div className={styles.actions}>
          <Button disabled={disabled} onClick={() => setDisagreeing(true)}>
            {t("disagree")}
          </Button>
          <Button kind="primary" disabled={disabled} onClick={() => save.mutate("agreed")}>
            {t("agree")}
          </Button>
        </div>
      )}
      {save.isError ? (
        <p role="alert" className={runStyles.error}>
          {save.error instanceof ApiError && save.error.status === 409 ? t("conflict_item") : save.error instanceof ApiError ? save.error.message : t("save_error")}
        </p>
      ) : null}
    </li>
  );
}

export function ChecklistScreen({ rid }: { rid: string }) {
  const { session } = useSession();
  const canReview = hasRole(session?.user.role, "reviewer");
  const run = useQuery({ queryKey: ["run", rid], queryFn: () => api.get("/v1/runs/{rid}", { params: { rid } }) });
  const list = useQuery({ queryKey: ["checklist", rid], queryFn: () => api.get("/v1/runs/{rid}/checklist", { params: { rid } }) });
  const findings = useQuery({ queryKey: ["findings", rid, "", "", ""], queryFn: () => api.get("/v1/runs/{rid}/findings", { params: { rid } }) });
  const rows = new Map((findings.data?.items ?? []).map((r) => [r.id, r]));
  const items = list.data?.items ?? [];
  const done = items.filter((i) => i.status !== "unchecked").length;
  const editable = run.data?.status === "waiting_review";
  const content = (
    <>
      {list.isPending || run.isPending ? <p role="status">{t("loading")}</p> : null}
      {list.isError || run.isError ? (
        <p role="alert" className={runStyles.error}>
          {(list.error ?? run.error) instanceof ApiError ? (list.error ?? run.error)?.message : t("load_error")}
        </p>
      ) : null}
      {run.data && list.data ? (
        <>
          <section className={runStyles.panel}>
            <div className={runStyles.head}>
              <h1 className={styles.heading}>
                {t("checklist_title")} <span className={runStyles.muted}>{run.data.project.name} · {run.data.run_no}</span> {run.data.is_mock ? <Badge flag="mock" /> : null}
              </h1>
              <span role="status" data-progress={`${done}/${items.length}`}>
                {fill(t("progress"), { done, total: items.length })}
              </span>
            </div>
            <p className={runStyles.muted}>{t("lead")}</p>
            {!canReview ? <p className={runStyles.notice}>{t("reviewer_only")}</p> : null}
            {!editable ? <p className={runStyles.warn}>{t("not_waiting")}</p> : null}
            {list.data.all_checked ? <p>{fill(t("all_done"), { total: items.length })}</p> : null}
          </section>
          {items.length === 0 ? (
            <p>{t("no_items")}</p>
          ) : (
            <ul className={styles.items}>
              {items.map((i) => (
                <Item key={`${i.finding_id}-${i.status}-${i.note ?? ""}`} rid={rid} item={i} row={rows.get(i.finding_id)} canReview={canReview} editable={editable} />
              ))}
            </ul>
          )}
          <div className={styles.bar}>
            <span>
              {fill(t("findings_summary"), { total: items.length })} ·{" "}
              <Link className={runStyles.link} href={`/runs/${rid}/findings`}>
                {t("findings_link")} →
              </Link>
            </span>
            {list.data.all_checked ? (
              <Link className={styles.primaryLink} href={`/runs/${rid}/review/decide`}>
                {t("go_decide")} →
              </Link>
            ) : (
              <span className={runStyles.linkOff} aria-disabled="true">
                {t("go_decide_locked")}
              </span>
            )}
          </div>
        </>
      ) : null}
    </>
  );
  return run.data ? (
    <RunFrame run={run.data} current="checklist">
      {content}
    </RunFrame>
  ) : (
    <div className={runStyles.page}>{content}</div>
  );
}
