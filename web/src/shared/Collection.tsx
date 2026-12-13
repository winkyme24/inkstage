import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import styles from "./ScreenPatterns.module.css";

type Paging = {
  page: number;
  onPrevious?: () => void;
  onNext?: () => void;
};

export function Pagination({ page, onPrevious, onNext }: Paging) {
  const { t } = useTranslation();
  return (
    <nav className={styles.paging} aria-label={t("patterns:pagination")}>
      {onPrevious && (
        <button type="button" onClick={onPrevious}>
          {t("patterns:previous")}
        </button>
      )}
      <span aria-current="page">{t("patterns:page", { page })}</span>
      {onNext && (
        <button type="button" onClick={onNext}>
          {t("patterns:next")}
        </button>
      )}
    </nav>
  );
}

type ListRow = {
  id: string;
  title: string;
  stamp?: string;
  description?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
};

export function SelectionList({
  label,
  rows,
  selectedId,
  onSelect,
  paging,
  state = "ready",
  empty,
}: {
  label: string;
  rows: readonly ListRow[];
  selectedId?: string;
  onSelect: (id: string) => void;
  paging?: Paging;
  state?: "loading" | "refreshing" | "ready";
  empty?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <section aria-label={label} aria-busy={state === "refreshing" || undefined}>
      {state === "loading" ? (
        <div
          role="status"
          aria-label={t("common:loading")}
          className={styles.listSkeleton}
        >
          <span />
          <span />
          <span />
        </div>
      ) : rows.length ? (
        <>
          <ul className={styles.list} role="list">
            {rows.map((row) => (
              <li
                className={styles.listRow}
                key={row.id}
                data-selected={row.id === selectedId || undefined}
              >
                {row.stamp && (
                  <span className={styles.stamp} aria-hidden="true">
                    {row.stamp}
                  </span>
                )}
                <div className={styles.listContent}>
                  <button
                    type="button"
                    className={styles.listTitle}
                    aria-current={row.id === selectedId || undefined}
                    onClick={() => onSelect(row.id)}
                  >
                    {row.title}
                  </button>
                  {row.description && (
                    <div className={styles.listMeta}>{row.description}</div>
                  )}
                </div>
                {(row.meta || row.actions) && (
                  <div className={styles.listEnd}>
                    {row.meta}
                    {row.actions}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </>
      ) : state === "ready" ? (
        (empty ?? <p>{t("patterns:empty")}</p>)
      ) : null}
      {paging && state !== "loading" && <Pagination {...paging} />}
    </section>
  );
}

type Column<Row> = {
  id: string;
  label: string;
  cell: (row: Row) => ReactNode;
  kind?: "number" | "actions" | "rowHeader";
};

export function DataTable<Row>({
  caption,
  columns,
  rows,
  rowId,
  state = "ready",
  empty,
}: {
  caption: string;
  columns: readonly Column<Row>[];
  rows: readonly Row[];
  rowId: (row: Row) => string;
  state?: "loading" | "refreshing" | "ready";
  empty?: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div
      className={styles.tableScroll}
      role="region"
      aria-label={caption}
      tabIndex={0}
    >
      <table
        className={styles.table}
        aria-busy={state === "refreshing" || undefined}
      >
        <caption>{caption}</caption>
        <thead>
          <tr>
            {columns.map((column) => (
              <th scope="col" key={column.id} data-kind={column.kind}>
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {state === "loading" ? (
            <tr>
              <td colSpan={columns.length}>
                <div
                  className={styles.listSkeleton}
                  role="status"
                  aria-label={t("common:loading")}
                >
                  <span />
                  <span />
                  <span />
                </div>
              </td>
            </tr>
          ) : rows.length ? (
            rows.map((row) => (
              <tr key={rowId(row)}>
                {columns.map((column) =>
                  column.kind === "rowHeader" ? (
                    <th scope="row" key={column.id}>
                      {column.cell(row)}
                    </th>
                  ) : (
                    <td key={column.id} data-kind={column.kind}>
                      {column.cell(row)}
                    </td>
                  ),
                )}
              </tr>
            ))
          ) : state === "ready" ? (
            <tr>
              <td colSpan={columns.length}>{empty ?? t("patterns:empty")}</td>
            </tr>
          ) : null}
        </tbody>
      </table>
    </div>
  );
}
