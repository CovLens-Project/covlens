"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { components } from "@covlens/contracts";
import { Badge, Button } from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../../lib/api";
import { useSession } from "../../../../../../lib/auth";
import { errorText } from "../../../../../../lib/errors";
import { POLL_INTERVAL_MS } from "../../../../../../lib/polling";
import { hasRole } from "../../../../../../lib/roles";
import { fill, folderName, keyName } from "../../../../../../lib/format";
import styles from "../../../projects.module.css";
import { ClauseText, ColumnHeads, ViewSwitch, parseView, type View } from "../../ClauseTextView";
import { ProjectFrame } from "../../ProjectHeader";
import { CompareDialog } from "./CompareDialog";
import { DeleteVersionDialog } from "./DeleteVersionDialog";
import { EditDialog } from "./EditDialog";
import { NotRedistributable, PageImageDialog, SourceLink } from "./PageImageDialog";

type ClauseOut = components["schemas"]["ClauseOut"];
type DocumentVersionOut = components["schemas"]["DocumentVersionOut"];

const t = (key: string) => labelFor("clause_view", key);
const d = (key: string) => labelFor("documents", key);

function ClauseHead({ clause, canShowImage, onPage }: { clause: ClauseOut; canShowImage: boolean; onPage: (n: number) => void }) {
  const from = clause.page_from;
  const to = clause.page_to ?? from;
  const pages: number[] = [];
  if (from !== null && from !== undefined && to !== null && to !== undefined) for (let n = from; n <= to; n++) pages.push(n);
  return (
    <div className={styles.clauseHead}>
      <span>{clause.clause_no}</span>
      {clause.heading && clause.heading !== clause.clause_no ? <span>{clause.heading}</span> : null}
      {pages.length > 0 ? <span>· {pages.length > 1 ? fill(t("page_range"), { from: pages[0] ?? 0, to: pages[pages.length - 1] ?? 0 }) : fill(t("page"), { page: pages[0] ?? 0 })}</span> : null}
      {canShowImage
        ? pages.map((n) => (
            <Button key={n} size="sm" onClick={() => onPage(n)}>
              {fill(t("view_page"), { page: n })}
            </Button>
          ))
        : null}
      {clause.needs_source_check ? <Badge flag="human_check" /> : null}
      {clause.labels?.filter((l) => l !== "not_applicable").map((l) => (
        <span key={l} className={styles.muted}>
          #{keyName(l)}
        </span>
      ))}
      {clause.refs?.map((r) => (
        <span key={`${r.kind}-${r.to_clause_no}`} className={styles.muted}>
          {labelFor("clause_ref_kind", r.kind)} {r.to_clause_no}
          {r.broken ? ` · ${t("ref_broken")}` : ""}
          {r.mismatch ? ` · ${t("ref_mismatch")}` : ""}
          {r.suggested_target ? ` (${t("ref_suggested")} ${r.suggested_target})` : ""}
        </span>
      ))}
    </div>
  );
}

// A failed or check-failed translation can be asked for again; once accepted the clause reads "translating" (D-47).
function RetryTranslation({ cid, onAccepted }: { cid: string; onAccepted: () => void }) {
  const retry = useMutation({ mutationFn: () => api.post("/v1/clauses/{cid}/translation", { params: { cid } }), onSuccess: onAccepted });
  return (
    <p>
      <Button size="sm" disabled={retry.isPending} onClick={() => retry.mutate()}>
        {t("retry_translation")}
      </Button>
      {retry.isError ? (
        <span role="alert" className={styles.error}>
          {" "}
          {errorText(retry.error, t("retry_translation_error"))}
        </span>
      ) : null}
    </p>
  );
}

function Clauses({ version, view, q, sourceUrl, canEdit }: { version: DocumentVersionOut; view: View; q: string; sourceUrl: string | null | undefined; canEdit: boolean }) {
  const [page, setPage] = useState<number | null>(null);
  const [requested, setRequested] = useState<ReadonlySet<string>>(new Set());
  const ready = version.ingest_status === "done";
  const query = useQuery({
    queryKey: ["clauses", version.id, q],
    enabled: ready,
    queryFn: () =>
      api.get("/v1/document-versions/{vid}/clauses", { params: { vid: version.id }, query: { q: q === "" ? undefined : q } }),
  });
  if (!ready) return <p className={styles.muted}>{t("not_ready")}</p>;
  function translationExtras(c: ClauseOut) {
    const failed = c.translation.status === "failed" || c.translation.status === "check_failed";
    if (!failed) return undefined;
    if (requested.has(c.id)) return { statusText: t("translating") };
    if (!canEdit) return undefined;
    return { action: <RetryTranslation cid={c.id} onAccepted={() => setRequested((prev) => new Set(prev).add(c.id))} /> };
  }
  return (
    <>
      {!version.redistributable ? <NotRedistributable sourceUrl={sourceUrl} /> : null}
      {query.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {query.isError ? (
        <p role="alert" className={styles.error}>
          {query.error instanceof ApiError ? query.error.message : labelFor("projects", "load_error")}
        </p>
      ) : null}
      {query.data && query.data.items.length === 0 ? <p className={styles.muted}>{t("empty")}</p> : null}
      {view === "both" && query.data && query.data.items.length > 0 ? <ColumnHeads /> : null}
      {query.data?.items.map((c) => (
        <article key={c.id} className={styles.clause} data-clause={c.clause_no}>
          <ClauseHead clause={c} canShowImage={version.redistributable} onPage={setPage} />
          <ClauseText view={view} excerpt={c.excerpt} translation={c.translation} extras={translationExtras(c)} />
        </article>
      ))}
      {page !== null ? <PageImageDialog vid={version.id} page={page} sourceUrl={sourceUrl} onClose={() => setPage(null)} /> : null}
    </>
  );
}

export function DocumentDetailScreen({ pid, did }: { pid: string; did: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const view = parseView(search.get("view"));
  const q = search.get("q") ?? "";
  const [text, setText] = useState(q);
  const { session } = useSession();
  const canEdit = hasRole(session?.user.role, "operator");
  const [dialog, setDialog] = useState<"compare" | "edit" | "delete" | null>(null);
  const client = useQueryClient();
  const detail = useQuery({
    queryKey: ["document", did],
    queryFn: () => api.get("/v1/documents/{did}", { params: { did } }),
    // Polls while a version is waiting or running, so a retried version walks through to done.
    refetchInterval: (query) => (query.state.data?.versions.some((v) => v.ingest_status === "queued" || v.ingest_status === "running") ? POLL_INTERVAL_MS : false),
  });
  const retryIngest = useMutation({
    mutationFn: (vid: string) => api.post("/v1/document-versions/{vid}/ingest:retry", { params: { vid } }),
    onSuccess: async () => {
      await Promise.all([client.invalidateQueries({ queryKey: ["document", did] }), client.invalidateQueries({ queryKey: ["documents", pid] })]);
    },
  });

  function setParam(key: "view" | "q" | "version", value: string) {
    const next = new URLSearchParams(search.toString());
    if (value === "") next.delete(key);
    else next.set(key, value);
    router.replace(`${pathname}?${next.toString()}`);
  }

  const doc = detail.data;
  const version = doc ? (doc.versions.find((v) => v.id === search.get("version")) ?? doc.latest_version ?? doc.versions[0]) : undefined;
  const failures = doc?.ingest_failures?.filter((f) => f.version_id === version?.id) ?? [];

  function onSearch(e: FormEvent) {
    e.preventDefault();
    setParam("q", text.trim());
  }

  return (
    <ProjectFrame pid={pid} active="documents">
      <p>
        <Link className={styles.link} href={`/projects/${pid}/documents`}>
          {d("back")}
        </Link>
      </p>
      {detail.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {detail.isError ? (
        <p role="alert" className={styles.error}>
          {detail.error.message}
        </p>
      ) : null}
      {doc ? (
        <>
          <section className={styles.panel}>
            <h2 className={styles.row}>
              {d("detail_title")} · {doc.title}
             
            </h2>
            <p className={styles.row}>
              <span>{labelFor("document_role", doc.role)}</span>
              <span className={styles.muted}>{folderName(doc.folder)}</span>
              <SourceLink url={doc.source_url} />
            </p>
            <p className={styles.muted}>{d("no_download_note")}</p>
            <div className={styles.row} role="group" aria-label={d("pick_version")}>
              {doc.versions.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  className={`${styles.pill} ${v.id === version?.id ? styles.pillActive : ""}`}
                  aria-pressed={v.id === version?.id}
                  onClick={() => setParam("version", v.id)}
                >
                  {v.version_label}
                </button>
              ))}
            </div>
            {version ? (
              <p className={styles.muted}>
                {d("version")} {version.version_label} · {d("valid_from")} {version.valid_from ?? "-"} · {d("valid_to")} {version.valid_to ?? "-"} · {d("language")} {version.language} ·{" "}
                {labelFor("ingest_status", version.ingest_status)}
               
              </p>
            ) : null}
            {failures.length > 0 || version?.ingest_status === "failed" ? (
              <div role="alert" className={styles.error}>
                <strong>{d("ingest_failures")}</strong>
                <ul>
                  {failures.map((f) => (
                    <li key={`${f.version_id}-${f.message}`}>
                      {f.message} · {fill(d("attempts"), { count: f.attempts })}
                    </li>
                  ))}
                </ul>
                {canEdit && version?.ingest_status === "failed" ? (
                  <Button kind="primary" disabled={retryIngest.isPending} onClick={() => retryIngest.mutate(version.id)}>
                    {retryIngest.isPending ? d("retry_ingest_busy") : d("retry_ingest")}
                  </Button>
                ) : null}
                {retryIngest.isError ? <p>{errorText(retryIngest.error, d("retry_ingest_error"))}</p> : null}
              </div>
            ) : null}
            {canEdit || doc.versions.length > 1 ? (
              <div className={styles.row}>
                {doc.versions.length > 1 ? <Button onClick={() => setDialog("compare")}>{d("compare_button")}</Button> : null}
                {canEdit ? <Button onClick={() => setDialog("edit")}>{d("edit_button")}</Button> : null}
                {canEdit && version ? <Button onClick={() => setDialog("delete")}>{d("delete_button")}</Button> : null}
              </div>
            ) : null}
          </section>
          <section className={styles.panel}>
            <h2>{t("title")}</h2>
            <div className={styles.row}>
              <ViewSwitch view={view} onChange={(v) => setParam("view", v)} />
              <form onSubmit={onSearch} className={styles.row} role="search">
                <input type="search" aria-label={t("search_label")} placeholder={t("search_placeholder")} value={text} onChange={(e) => setText(e.target.value)} />
                <Button type="submit">{d("search_button")}</Button>
              </form>
            </div>
            {version ? <Clauses version={version} view={view} q={q} sourceUrl={doc.source_url} canEdit={canEdit} /> : null}
          </section>
          {dialog === "compare" ? <CompareDialog doc={doc} onClose={() => setDialog(null)} /> : null}
          {dialog === "edit" ? <EditDialog pid={pid} doc={doc} version={version} onClose={() => setDialog(null)} /> : null}
          {dialog === "delete" && version ? <DeleteVersionDialog pid={pid} doc={doc} version={version} onClose={() => setDialog(null)} /> : null}
        </>
      ) : null}
    </ProjectFrame>
  );
}
