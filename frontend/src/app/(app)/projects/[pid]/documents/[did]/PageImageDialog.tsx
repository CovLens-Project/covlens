"use client";

import { useQuery } from "@tanstack/react-query";
import { Dialog } from "../../../../../../components/ui";
import { labelFor } from "../../../../../../components/ui/labels";
import { ApiError, api } from "../../../../../../lib/api";
import { fill } from "../../../../../../lib/format";
import styles from "../../../projects.module.css";

const t = (key: string) => labelFor("clause_view", key);

export function SourceLink({ url }: { url: string | null | undefined }) {
  if (!url) return <span className={styles.muted}>{labelFor("documents", "no_source")}</span>;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer">
      {labelFor("documents", "source_link")}
    </a>
  );
}

// A document that cannot be redistributed shows no page image (05 §1). The project lead asked for no
// notice sentence about it, so only the source link is left, and nothing when there is no link.
export function NotRedistributable({ sourceUrl }: { sourceUrl: string | null | undefined }) {
  if (!sourceUrl) return null;
  return (
    <p>
      <SourceLink url={sourceUrl} />
    </p>
  );
}

// bbox is [x0, y0, x1, y1] as fractions of the page (05 §1 gives no unit; see the task report).
function boxStyle(b: readonly number[]) {
  const [x0 = 0, y0 = 0, x1 = 0, y1 = 0] = b;
  return { left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` };
}

// Also used by the rule evidence panel, where the signed URL arrives inside the evidence item.
export function PageImageBox({ url, alt, bboxes }: { url: string; alt: string; bboxes: readonly (readonly number[])[] }) {
  return (
    <div className={styles.pageBox}>
      {/* Short-lived signed URL; next/image optimisation does not apply. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={url} alt={alt} />
      {bboxes.map((b, i) => (
        <div key={i} className={styles.bbox} data-testid="bbox" title={t("evidence_box")} style={boxStyle(b)} />
      ))}
    </div>
  );
}

export function PageImageDialog({ vid, page, sourceUrl, onClose }: { vid: string; page: number; sourceUrl: string | null | undefined; onClose: () => void }) {
  const query = useQuery({
    queryKey: ["page-image", vid, page],
    queryFn: () => api.get("/v1/document-versions/{vid}/pages/{n}", { params: { vid, n: page } }),
  });
  const forbidden = query.error instanceof ApiError && query.error.status === 403;
  return (
    <Dialog open title={`${t("page_image_title")} · ${fill(t("page"), { page })}`} cancelLabel={t("close")} onCancel={onClose} size="wide">
      {query.isPending ? <p role="status">{labelFor("projects", "loading")}</p> : null}
      {forbidden ? <NotRedistributable sourceUrl={sourceUrl} /> : null}
      {query.isError && !forbidden ? (
        <p role="alert" className={styles.error}>
          {t("page_load_error")} {query.error.message}
        </p>
      ) : null}
      {query.data ? <PageImageBox url={query.data.page_image_url} alt={fill(t("page_image_alt"), { page })} bboxes={query.data.bboxes ?? []} /> : null}
    </Dialog>
  );
}
