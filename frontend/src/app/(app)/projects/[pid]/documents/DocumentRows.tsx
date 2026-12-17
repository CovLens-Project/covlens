import Link from "next/link";
import type { components } from "@covlens/contracts";
import { labelFor } from "../../../../../components/ui/labels";
import { fill, folderName } from "../../../../../lib/format";
import { Icon } from "../../../../../components/ui";
import styles from "../assetTabs.module.css";
import pageStyles from "../../projects.module.css";

type DocumentOut = components["schemas"]["DocumentOut"];

const t = (key: string) => labelFor("documents", key);
const READABLE = new Set(["contract", "license", "approval", "notice", "signed_terms"]);

function extOf(title: string): string {
  const dot = title.lastIndexOf(".");
  return dot === -1 ? "" : title.slice(dot + 1).toUpperCase();
}

// Folder header card of the team screen: folder glyph, name, and file counts by processing state.
export function FolderHead({ folder, docs }: { folder: string; docs: readonly DocumentOut[] }) {
  const status = (d: DocumentOut) => d.latest_version?.ingest_status ?? "queued";
  const waiting = docs.filter((d) => status(d) === "queued" || status(d) === "running").length;
  const failed = docs.filter((d) => status(d) === "failed").length;
  return (
    <div className={pageStyles.fhead} data-folder-head={folder}>
      <span className={pageStyles.fdicoBig}>
        <Icon name="folder" size={20} />
      </span>
      <div className={styles.rmain}>
        <b className={styles.rtitle}>{folderName(folder)}</b>
        <div className={styles.vnums}>
          <div>
            <small>{t("head_files")}</small>
            <b>{fill(t("folder_count"), { count: docs.length })}</b>
          </div>
          <div>
            <small>{t("head_waiting")}</small>
            <b>{waiting}</b>
          </div>
          <div>
            <small>{t("head_failed")}</small>
            <b>{failed}</b>
          </div>
        </div>
      </div>
    </div>
  );
}

// One document of a folder as the team screen's card row: type chip, public-original chip, title, version facts, pencil.
export function DocumentRow({ pid, doc }: { pid: string; doc: DocumentOut }) {
  const v = doc.latest_version;
  const readable = READABLE.has(doc.role) && v?.ingest_status === "done";
  const href = `/projects/${pid}/documents/${doc.id}`;
  return (
    <div className={`${styles.rcard} ${styles.rcardIcon} ${styles.docRow}`} data-doc={doc.id}>
      <span className={styles.fico}>{extOf(doc.title)}</span>
      <div className={styles.rmain}>
        <div className={styles.rtop}>
          {v?.redistributable ? <span className={styles.tag}>{t("public_original")}</span> : null}
          {v && v.ingest_status !== "done" ? <span className={styles.tag}>{labelFor("ingest_status", v.ingest_status)}</span> : null}
        </div>
        <Link className={styles.rtitle} href={href}>
          {doc.title}
        </Link>
        <small>{labelFor("document_role", doc.role)}</small>
        <div className={styles.vnums}>
          {v ? (
            <>
              <div>
                <small>{t("version")}</small>
                <b>{v.version_label}</b>
              </div>
              {v.valid_from ? (
                <div>
                  <small>{t("valid_from")}</small>
                  <b>{v.valid_from}</b>
                </div>
              ) : null}
              <div>
                <small>{t("language")}</small>
                <b>{v.language}</b>
              </div>
            </>
          ) : (
            <div>
              <b>{t("no_version")}</b>
            </div>
          )}
        </div>
      </div>
      <div className={styles.docSide}>
        <Link className={styles.pencil} href={href} aria-label={t("edit_button")}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4" />
          </svg>
        </Link>
        {readable ? (
          <Link className={styles.btn} href={href}>
            {t("view")}
          </Link>
        ) : null}
      </div>
    </div>
  );
}
