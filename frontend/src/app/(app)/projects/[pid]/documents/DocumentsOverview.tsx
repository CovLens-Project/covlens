import Link from "next/link";
import type { components } from "@covlens/contracts";
import { Icon } from "../../../../../components/ui";
import { labelFor } from "../../../../../components/ui/labels";
import { fill, folderName } from "../../../../../lib/format";
import styles from "../assetTabs.module.css";

type DocumentOut = components["schemas"]["DocumentOut"];

const t = (key: string) => labelFor("documents", key);
// Roles whose text the reader shows side by side with the Korean translation.
const READABLE = new Set(["contract", "license", "approval", "notice", "signed_terms"]);
const statusOf = (d: DocumentOut) => d.latest_version?.ingest_status ?? "queued";

function extOf(title: string): string {
  const dot = title.lastIndexOf(".");
  return dot === -1 ? "" : title.slice(dot + 1).toUpperCase();
}

// Ready/failed/waiting share of one folder, drawn as the wireframe's segmented bar.
function StatusBar({ docs }: { docs: readonly DocumentOut[] }) {
  const n = docs.length || 1;
  const part = (s: string) => (docs.filter((d) => statusOf(d) === s).length / n) * 100;
  const waiting = part("queued") + part("running");
  return (
    <span className={styles.sbar} aria-hidden="true">
      <span className={styles.sOk} style={{ width: `${part("done")}%` }} />
      <span className={styles.sBad} style={{ width: `${part("failed")}%` }} />
      <span className={styles.sWait} style={{ width: `${waiting}%` }} />
    </span>
  );
}

// "모든 폴더" view of wireframe v3: extraction call-out, per-folder status cards, contract reader list.
export function DocumentsOverview({ pid, docs, folders }: { pid: string; docs: readonly DocumentOut[]; folders: readonly string[] }) {
  const readable = docs.filter((d) => READABLE.has(d.role) && statusOf(d) === "done");
  return (
    <div>
      <section className={`${styles.panel} ${styles.extract}`}>
        <div>
          <h2>{t("extract_title")}</h2>
          <p>{t("extract_body")}</p>
        </div>
        <Link className={`${styles.btn} ${styles.btnPrimary}`} href={`/projects/${pid}/rules`}>
          {t("extract_go")} <span aria-hidden="true">→</span>
        </Link>
      </section>
      <section className={styles.panel} aria-labelledby="doc-status">
        <div className={styles.panelHead}>
          <h2 id="doc-status">{t("status_title")}</h2>
          <span className={styles.req}>{t("required")}</span>
        </div>
        <div className={styles.fgrid}>
          {folders.map((f) => {
            const inFolder = docs.filter((d) => d.folder === f);
            return (
              <div key={f} className={styles.fcard} data-folder={f}>
                <span className={styles.ficon}>
                  <Icon name="folder" size={16} />
                </span>
                <b>{folderName(f)}</b>
                <small>{fill(t("folder_count"), { count: inFolder.length })}</small>
                <StatusBar docs={inFolder} />
                <ul className={styles.flist}>
                  {inFolder.map((d) => (
                    <li key={d.id} className={statusOf(d) === "failed" ? styles.failed : undefined}>
                      {d.title}
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      </section>
      {readable.length > 0 ? (
        <section className={styles.panel} aria-labelledby="doc-read">
          <h2 id="doc-read">{t("read_title")}</h2>
          <p className={styles.small}>{t("read_body")}</p>
          <div className={styles.rcards}>
            {readable.map((d) => (
              <div key={d.id} className={`${styles.rcard} ${styles.rcardIcon}`}>
                <span className={styles.fico}>{extOf(d.title)}</span>
                <div className={styles.rmain}>
                  <b className={styles.rtitle}>{d.title}</b>
                  <small>
                    {fill(t("read_meta"), { version: d.latest_version?.version_label ?? "-", valid: d.latest_version?.valid_from ?? t("valid_unknown") })}
                  </small>
                </div>
                <Link className={styles.btn} href={`/projects/${pid}/documents/${d.id}`}>
                  {t("view")}
                </Link>
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}
