"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { components } from "@covlens/contracts";
import { Button, Icon, Table, type Column } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../lib/api";
import { useSession } from "../../../../../lib/auth";
import { hasRole } from "../../../../../lib/roles";
import styles from "../../projects.module.css";
import { ProjectFrame } from "../ProjectHeader";
import { UploadDialog } from "./UploadDialog";
import { DocumentsOverview } from "./DocumentsOverview";

type DocumentOut = components["schemas"]["DocumentOut"];

const t = (key: string) => labelFor("documents", key);

function useDocuments(pid: string, folder: string, q: string) {
  return useQuery({
    queryKey: ["documents", pid, folder, q],
    queryFn: () =>
      api.get("/v1/projects/{pid}/documents", {
        params: { pid },
        query: {
          folder: folder === "" ? undefined : folder,
          q: q === "" ? undefined : q,
        },
      }),
  });
}

export function DocumentsScreen({ pid }: { pid: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const { session } = useSession();
  // Folder and search term live in the URL, not in client state (frontend/CLAUDE.md).
  const folder = search.get("folder") ?? "";
  const q = search.get("q") ?? "";
  const [text, setText] = useState(q);
  const [uploading, setUploading] = useState(false);

  const all = useDocuments(pid, "", "");
  const list = useDocuments(pid, folder, q);

  function setParam(key: "folder" | "q", value: string) {
    const next = new URLSearchParams(search.toString());
    if (value === "") next.delete(key);
    else next.set(key, value);
    const qs = next.toString();
    router.replace(qs === "" ? pathname : `${pathname}?${qs}`);
  }

  const counts = new Map<string, number>();
  for (const d of all.data?.items ?? [])
    counts.set(d.folder, (counts.get(d.folder) ?? 0) + 1);
  const folders = Array.from(counts.keys());

  const columns: readonly Column<DocumentOut>[] = [
    {
      key: "title",
      header: t("col_title"),
      render: (d) => (
        <span className={styles.row}>
          <Link
            className={styles.link}
            href={`/projects/${pid}/documents/${d.id}`}
          >
            {d.title}
          </Link>
        </span>
      ),
    },
    {
      key: "role",
      header: t("col_role"),
      render: (d) => labelFor("document_role", d.role),
    },
    {
      key: "version",
      header: t("col_version"),
      render: (d) =>
        d.latest_version ? (
          <>
            {d.latest_version.version_label}
            {d.latest_version.valid_from ? (
              <div className={styles.muted}>{d.latest_version.valid_from}</div>
            ) : null}
          </>
        ) : (
          t("no_version")
        ),
    },
    {
      key: "status",
      header: t("col_status"),
      render: (d) =>
        d.latest_version
          ? labelFor("ingest_status", d.latest_version.ingest_status)
          : "-",
    },
  ];

  function onSearch(e: FormEvent) {
    e.preventDefault();
    setParam("q", text.trim());
  }

  return (
    <ProjectFrame pid={pid} active="documents">
      <div className={styles.layout}>
        <aside>
          {hasRole(session?.user.role, "operator") ? (
            <Button kind="primary" onClick={() => setUploading(true)}>
              <Icon name="upload" size={18} />
              {t("upload_button")}
            </Button>
          ) : null}
          <ul className={styles.folders} aria-label={t("folders_label")}>
            <li>
              <button
                type="button"
                className={`${styles.folderBtn} ${folder === "" ? styles.folderActive : ""}`}
                aria-pressed={folder === ""}
                onClick={() => setParam("folder", "")}
              >
                <span className={styles.folderName}>
                  <Icon name="layers" size={16} />
                  {t("all_folders")}
                </span>
                <span>{all.data?.total ?? 0}</span>
              </button>
            </li>
            {folders.map((f) => (
              <li key={f}>
                <button
                  type="button"
                  className={`${styles.folderBtn} ${folder === f ? styles.folderActive : ""}`}
                  aria-pressed={folder === f}
                  onClick={() => setParam("folder", f)}
                >
                  <span className={styles.folderName}>
                    <Icon name="folder" size={16} />
                    {f}
                  </span>
                  <span>{counts.get(f)}</span>
                </button>
              </li>
            ))}
          </ul>
        </aside>
        {folder === "" && q === "" ? (
          <DocumentsOverview
            pid={pid}
            docs={all.data?.items ?? []}
            folders={folders}
          />
        ) : (
          <section className={styles.panel}>
            <form onSubmit={onSearch} className={styles.search} role="search">
              <input
                type="search"
                aria-label={t("search_label")}
                placeholder={t("search_placeholder")}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
              <Button type="submit">{t("search_button")}</Button>
            </form>
            {list.isPending ? (
              <p role="status">{labelFor("projects", "loading")}</p>
            ) : null}
            {list.isError ? (
              <p role="alert" className={styles.error}>
                {list.error instanceof ApiError
                  ? list.error.message
                  : labelFor("projects", "load_error")}
              </p>
            ) : null}
            {list.data ? (
              <Table
                columns={columns}
                rows={list.data.items}
                rowKey={(d) => d.id}
                emptyText={t("empty")}
              />
            ) : null}
          </section>
        )}
      </div>
      {uploading ? (
        <UploadDialog
          pid={pid}
          folders={folders}
          onClose={() => setUploading(false)}
        />
      ) : null}
    </ProjectFrame>
  );
}
