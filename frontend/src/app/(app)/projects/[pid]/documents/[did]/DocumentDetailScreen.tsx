"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { components } from "@covlens/contracts";
import { Badge, Button } from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../../lib/api";
import { fill } from "../../../../../../lib/format";
import styles from "../../../projects.module.css";
import { ProjectFrame } from "../../ProjectHeader";
import { NotRedistributable, PageImageDialog, SourceLink } from "./PageImageDialog";

type ClauseOut = components["schemas"]["ClauseOut"];
type DocumentVersionOut = components["schemas"]["DocumentVersionOut"];

const t = (key: string) => labelFor("clause_view", key);
const d = (key: string) => labelFor("documents", key);

const VIEWS = ["source", "ko", "both"] as const;
type View = (typeof VIEWS)[number];
const VIEW_LABEL: Record<View, string> = { source: "view_source", ko: "view_ko", both: "view_both" };

function parseView(raw: string | null): View {
  return VIEWS.find((v) => v === raw) ?? "both";
}

function MachineTag() {
  return <span className={styles.muted}>[{t("machine_translation")}]</span>;
}

function Translation({ clause }: { clause: ClauseOut }) {
  const tr = clause.translation;
  const showStatus = tr.status !== "done";
  return (
    <div data-translation-status={tr.status}>
      {tr.text_ko ? (
        <p className={styles.clauseText}>
          <MachineTag /> {tr.text_ko}
        </p>
      ) : (
        <>
          <p className={styles.clauseText}>{clause.excerpt}</p>
          <p className={styles.muted}>{t("no_translation")}</p>
        </>
      )}
      {showStatus ? <p role="status">{labelFor("translation_status", tr.status)}</p> : null}
      {tr.status === "check_failed" && tr.check_notes && tr.check_notes.length > 0 ? (
        <ul aria-label={t("check_notes")}>
          {tr.check_notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function ClauseHead({ clause, canShowImage, onPage }: { clause: ClauseOut; canShowImage: boolean; onPage: (n: number) => void }) {
  const from = clause.page_from;
  const to = clause.page_to ?? from;
  const pages: number[] = [];
  if (from !== null && from !== undefined && to !== null && to !== undefined) for (let n = from; n <= to; n++) pages.push(n);
  return (
    <div className={styles.clauseHead}>
      <span>{clause.clause_no}</span>
      {clause.heading ? <span>{clause.heading}</span> : null}
      {pages.length > 0 ? <span>· {pages.length > 1 ? fill(t("page_range"), { from: pages[0] ?? 0, to: pages[pages.length - 1] ?? 0 }) : fill(t("page"), { page: pages[0] ?? 0 })}</span> : null}
      {canShowImage
        ? pages.map((n) => (
            <Button key={n} size="sm" onClick={() => onPage(n)}>
              {fill(t("view_page"), { page: n })}
            </Button>
          ))
        : null}
      {clause.needs_source_check ? <Badge flag="human_check" /> : null}
      {clause.labels?.map((l) => (
        <span key={l} className={styles.muted}>
          #{l}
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

function Clauses({ version, view, q, sourceUrl }: { version: DocumentVersionOut; view: View; q: string; sourceUrl: string | null | undefined }) {
  const [page, setPage] = useState<number | null>(null);
  const ready = version.ingest_status === "done";
  const query = useQuery({
    queryKey: ["clauses", version.id, q],
    enabled: ready,
    queryFn: () =>
      api.get("/v1/document-versions/{vid}/clauses", { params: { vid: version.id }, query: { q: q === "" ? undefined : q } }),
  });
  if (!ready) return <p className={styles.muted}>{t("not_ready")}</p>;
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
      {view === "both" && query.data && query.data.items.length > 0 ? (
        <div className={styles.cols}>
          <h3 className={styles.colHead}>{t("source_column")}</h3>
          <h3 className={styles.colHead}>
            {t("ko_column")} <MachineTag />
          </h3>
        </div>
      ) : null}
      {query.data?.items.map((c) => (
        <article key={c.id} className={styles.clause} data-clause={c.clause_no}>
          <ClauseHead clause={c} canShowImage={version.redistributable} onPage={setPage} />
          {view === "source" ? <p className={styles.clauseText}>{c.excerpt}</p> : null}
          {view === "ko" ? <Translation clause={c} /> : null}
          {view === "both" ? (
            <div className={styles.cols}>
              <p className={styles.clauseText}>{c.excerpt}</p>
              <Translation clause={c} />
            </div>
          ) : null}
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
  const detail = useQuery({ queryKey: ["document", did], queryFn: () => api.get("/v1/documents/{did}", { params: { did } }) });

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
              {doc.is_mock ? <Badge flag="mock" /> : null}
            </h2>
            <p className={styles.row}>
              <span>{labelFor("document_role", doc.role)}</span>
              <span className={styles.muted}>{doc.folder}</span>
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
                {version.is_mock ? <Badge flag="mock" /> : null}
              </p>
            ) : null}
            {failures.length > 0 ? (
              <div role="alert" className={styles.error}>
                <strong>{d("ingest_failures")}</strong>
                <ul>
                  {failures.map((f) => (
                    <li key={`${f.version_id}-${f.message}`}>
                      {f.message} · {fill(d("attempts"), { count: f.attempts })}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </section>
          <section className={styles.panel}>
            <h2>{t("title")}</h2>
            <div className={styles.row}>
              <div className={styles.viewSwitch} role="group" aria-label={t("view_label")}>
                {VIEWS.map((v) => (
                  <button
                    key={v}
                    type="button"
                    className={`${styles.pill} ${v === view ? styles.pillActive : ""}`}
                    aria-pressed={v === view}
                    onClick={() => setParam("view", v)}
                  >
                    {t(VIEW_LABEL[v])}
                  </button>
                ))}
              </div>
              {view !== "source" ? <MachineTag /> : null}
              <form onSubmit={onSearch} className={styles.row} role="search">
                <input type="search" aria-label={t("search_label")} placeholder={t("search_placeholder")} value={text} onChange={(e) => setText(e.target.value)} />
                <Button type="submit">{d("search_button")}</Button>
              </form>
            </div>
            {version ? <Clauses version={version} view={view} q={q} sourceUrl={doc.source_url} /> : null}
          </section>
        </>
      ) : null}
    </ProjectFrame>
  );
}
