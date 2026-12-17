import styles from "./reports.module.css";

// Prototype .empty: a dashed grey box, bold line then a muted hint.
export function EmptyBox({ title, hint }: { title: string; hint: string }) {
  return (
    <div className={styles.empty}>
      <h3>{title}</h3>
      <p>{hint}</p>
    </div>
  );
}
