"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { LABELS_KO } from "@covlens/contracts";
import { api } from "../../../../lib/api";
import { errorText } from "../../../../lib/errors";
import { fill, formatDateTime, joinMeta, periodText } from "../../../../lib/format";
import { PublicationDoc, PublicationExtras } from "../../reports/PublicationBody";
import styles from "../../reports/reports.module.css";

const p = (key: keyof typeof LABELS_KO.publication) => LABELS_KO.publication[key];

// Screen 47: one issued version on its own page; the list's expanded view shows the same parts.
export function PublicationScreen({ pubid }: { pubid: string }) {
  const q = useQuery({ queryKey: ["publication", pubid], queryFn: () => api.get("/v1/publications/{pubid}", { params: { pubid } }) });
  if (q.isPending) return <p role="status">{p("loading")}</p>;
  if (q.isError)
    return (
      <p role="alert" className={styles.error}>
        {errorText(q.error, p("load_error"))}
      </p>
    );
  const pub = q.data;
  return (
    <div className={styles.page}>
      <p>
        <Link className={styles.btnSmall} href={`/reports?project=${pub.project?.id ?? ""}`}>
          {p("back_list")}
        </Link>
      </p>
      <section className={styles.panel} aria-labelledby="pub-title">
        <h2 id="pub-title">{fill(p("page_title"), { version: pub.version })}</h2>
        <p className={styles.meta}>{joinMeta([pub.project?.name, pub.period_label && periodText({ period_label: pub.period_label }), pub.run_no, fill(p("approved_at"), { at: formatDateTime(pub.published_at) })])}</p>
        <div className={styles.rpv}>
          <div>
            <PublicationDoc pub={pub} />
            <PublicationExtras pub={pub} />
          </div>
          <div className={styles.side}>
            {pub.previous_publication_id && pub.previous_version ? (
              <Link className={styles.btnSmall} href={`/publications/${pub.previous_publication_id}`}>
                {fill(p("prev_version"), { version: pub.previous_version })}
              </Link>
            ) : null}
            <Link className={styles.btnSmall} href={`/history?run=${pub.run_id}`}>
              {p("related_run")}
            </Link>
            <Link className={styles.btnSmall} href={`/runs/${pub.run_id}/audit`}>
              {p("audit_link")}
            </Link>
          </div>
        </div>
      </section>
    </div>
  );
}
