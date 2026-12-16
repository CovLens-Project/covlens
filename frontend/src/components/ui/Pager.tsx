import { labelFor } from "./labels";
import styles from "./Pager.module.css";

// Total count is bold in the wireframe, so split the template around {total}.
function summary(total: number, from: number, to: number) {
  const [before = "", after = ""] = labelFor("shell", "pager").replace("{from}", String(from)).replace("{to}", String(to)).split("{total}");
  return (
    <>
      {before}
      <b>{total}</b>
      {after}
    </>
  );
}

type PagerProps = {
  total: number;
  page: number;
  pageSize: number;
  onPage: (page: number) => void;
};

// Wireframe v3 pager: "전체 N건 중 a-b" left, numbered pages right (first, last, ±2 around current).
export function Pager({ total, page, pageSize, onPage }: PagerProps) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const current = Math.min(Math.max(1, page), pages);
  const from = total === 0 ? 0 : (current - 1) * pageSize + 1;
  const to = Math.min(current * pageSize, total);
  const nums = [...new Set([1, current - 2, current - 1, current, current + 1, current + 2, pages])]
    .filter((p) => p >= 1 && p <= pages)
    .sort((a, b) => a - b);
  const items: (number | "gap")[] = [];
  nums.forEach((p, i) => {
    const prev = nums[i - 1];
    if (prev !== undefined && p - prev > 1) items.push("gap");
    items.push(p);
  });
  return (
    <div className={styles.pager}>
      <span>{summary(total, from, to)}</span>
      <nav className={styles.nums} aria-label={labelFor("shell", "pager_label")}>
        <button type="button" onClick={() => onPage(current - 1)} disabled={current <= 1} aria-label={labelFor("shell", "prev_page")}>
          ‹
        </button>
        {items.map((p, i) =>
          p === "gap" ? (
            <span key={`gap-${i}`} className={styles.gap}>
              …
            </span>
          ) : (
            <button
              key={p}
              type="button"
              className={p === current ? styles.on : undefined}
              aria-current={p === current ? "page" : undefined}
              onClick={() => onPage(p)}
            >
              {p}
            </button>
          ),
        )}
        <button type="button" onClick={() => onPage(current + 1)} disabled={current >= pages} aria-label={labelFor("shell", "next_page")}>
          ›
        </button>
      </nav>
    </div>
  );
}
