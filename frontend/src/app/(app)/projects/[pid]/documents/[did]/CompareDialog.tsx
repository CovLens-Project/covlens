"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { components } from "@covlens/contracts";
import { Dialog } from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { api } from "../../../../../../lib/api";
import { errorText } from "../../../../../../lib/errors";
import { fill } from "../../../../../../lib/format";
import styles from "../../../projects.module.css";

type DocumentDetail = components["schemas"]["DocumentDetail"];
type ClauseDiffItem = components["schemas"]["ClauseDiffItem"];

const d = (key: string) => labelFor("documents", key);

function Heading({ item }: { item: ClauseDiffItem }) {
  return (
    <div className={styles.clauseHead}>
      <span>{item.clause_no}</span>
      {item.heading && item.heading !== item.clause_no ? <span>{item.heading}</span> : null}
    </div>
  );
}

function Group({ title, items, kind }: { title: string; items: readonly ClauseDiffItem[]; kind: "added" | "removed" | "changed" }) {
  if (items.length === 0) return null;
  return (
    <section aria-label={title} data-diff={kind}>
      <h3>
        {title} · {items.length}
      </h3>
      {items.map((item) => (
        <article key={item.clause_no} className={styles.clause} data-clause={item.clause_no}>
          <Heading item={item} />
          {kind === "changed" ? (
            <div className={styles.cols}>
              <div>
                <h4 className={styles.colHead}>{d("compare_before")}</h4>
                <p className={`${styles.clauseText} ${styles.diffOld}`}>{item.from_excerpt}</p>
              </div>
              <div>
                <h4 className={styles.colHead}>{d("compare_after")}</h4>
                <p className={`${styles.clauseText} ${styles.diffNew}`}>{item.excerpt}</p>
              </div>
            </div>
          ) : (
            <p className={`${styles.clauseText} ${kind === "removed" ? styles.diffOld : styles.diffNew}`}>{item.excerpt}</p>
          )}
        </article>
      ))}
    </section>
  );
}

// Screen 10. Both ids go to the API as `from` and `to`: the older version first.
export function CompareDialog({ doc, onClose }: { doc: DocumentDetail; onClose: () => void }) {
  const [to, setTo] = useState(doc.versions[0]?.id ?? "");
  const [from, setFrom] = useState(doc.versions[1]?.id ?? "");
  const ready = from !== "" && to !== "" && from !== to;
  const diff = useQuery({
    queryKey: ["compare", doc.id, from, to],
    enabled: ready,
    queryFn: () => api.get("/v1/documents/{did}/compare", { params: { did: doc.id }, query: { from, to } }),
  });
  const options = doc.versions.map((v) => (
    <option key={v.id} value={v.id}>
      {v.version_label}
      {v.valid_from ? ` · ${v.valid_from}` : ""}
    </option>
  ));
  const counts = diff.data?.counts;
  return (
    <Dialog open title={`${d("compare_title")} · ${doc.title}`} cancelLabel={d("compare_close")} onCancel={onClose} size="wide">
      <div className={styles.grid2}>
        <label className={styles.field}>
          {d("compare_from")}
          <select value={from} onChange={(e) => setFrom(e.target.value)}>
            {options}
          </select>
        </label>
        <label className={styles.field}>
          {d("compare_to")}
          <select value={to} onChange={(e) => setTo(e.target.value)}>
            {options}
          </select>
        </label>
      </div>
      {!ready ? <p className={styles.muted}>{d("compare_same_pick")}</p> : null}
      {ready && diff.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {diff.isError ? (
        <p role="alert" className={styles.error}>
          {errorText(diff.error, d("compare_error"))}
        </p>
      ) : null}
      {ready && diff.data && counts ? (
        <>
          <p role="status" data-testid="diff-counts">
            {fill(d("compare_counts"), { added: counts.added, removed: counts.removed, changed: counts.changed, same: counts.same })}
          </p>
          {counts.added + counts.removed + counts.changed === 0 ? <p className={styles.muted}>{d("compare_no_diff")}</p> : null}
          <Group title={d("compare_changed")} items={diff.data.changed} kind="changed" />
          <Group title={d("compare_added")} items={diff.data.added} kind="added" />
          <Group title={d("compare_removed")} items={diff.data.removed} kind="removed" />
        </>
      ) : null}
    </Dialog>
  );
}
