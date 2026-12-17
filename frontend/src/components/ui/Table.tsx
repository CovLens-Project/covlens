import type { ReactNode } from "react";
import styles from "./Table.module.css";

export type Column<Row> = {
  key: string;
  header: ReactNode;
  render: (row: Row) => ReactNode;
  align?: "left" | "right";
};

type TableProps<Row> = {
  columns: readonly Column<Row>[];
  rows: readonly Row[];
  rowKey: (row: Row) => string;
  // Caller supplies the empty-state text (user-facing copy is not hardcoded here).
  emptyText: string;
  // The row shown in a detail panel below the table (wireframe v3 tr.sel: grey fill, black left edge).
  selectedKey?: string;
  // Tables whose cells hold several lines (the verdict table) align them to the top.
  alignTop?: boolean;
};

export function Table<Row>({ columns, rows, rowKey, emptyText, selectedKey, alignTop }: TableProps<Row>) {
  return (
    <div className={styles.scroll}>
      <table className={alignTop ? `${styles.table} ${styles.top}` : styles.table}>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={c.align === "right" ? styles.right : undefined}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td className={styles.empty} colSpan={columns.length}>
                {emptyText}
              </td>
            </tr>
          ) : (
            rows.map((row) => (
              <tr key={rowKey(row)} className={selectedKey !== undefined && rowKey(row) === selectedKey ? styles.selected : undefined}>
                {columns.map((c) => (
                  <td key={c.key} className={c.align === "right" ? styles.right : undefined}>
                    {c.render(row)}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
