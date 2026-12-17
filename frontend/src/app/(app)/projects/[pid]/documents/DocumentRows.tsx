import Link from "next/link";
import type { components } from "@covlens/contracts";
import { labelFor } from "../../../../../components/ui/labels";
import { fill } from "../../../../../lib/format";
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
        <b className={styles.rtitle}>{folder}</b>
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

// One document of a folder as the team screen's card row: type chip, role tag, title, version facts.
export function DocumentRow({ pid, doc }: { pid: string; doc: DocumentOut }) {
  const v = doc.latest_version;
  const readable = READABLE.has(doc.role) && v?.ingest_status === "done";
  return (
    <div className={`${styles.rcard} ${styles.rcardIcon}`} data-doc={doc.id}>
      <span className={styles.fico}>{extOf(doc.title)}</span>
      <div className={styles.rmain}>
        <div className={styles.rtop}>
          <span className={styles.tag}>{labelFor("document_role", doc.role)}</span>
          {v ? <span className={styles.tag}>{labelFor("ingest_status", v.ingest_status)}</span> : null}
        </div>
        <Link className={styles.rtitle} href={`/projects/${pid}/documents/${doc.id}`}>
          {doc.title}
        </Link>
        <div className={styles.vnums}>
          {v ? (
            <>
              <div>
                <small>{t("col_version")}</small>
                <b>{v.version_label}</b>
              </div>
              {v.valid_from ? (
                <div>
                  <small>{t("valid_from")}</small>
                  <b>{v.valid_from}</b>
                </div>
              ) : null}
            </>
          ) : (
            <div>
              <b>{t("no_version")}</b>
            </div>
          )}
        </div>
      </div>
      {readable ? (
        <Link className={styles.btn} href={`/projects/${pid}/documents/${doc.id}`}>
          {t("view")}
        </Link>
      ) : null}
    </div>
  );
}
