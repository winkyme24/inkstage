import { useId, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent, MouseEvent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { QuietAction } from "./Actions";
import { CardStamp } from "./VisualPieces";
import styles from "./ScreenPatterns.module.css";

type Paging = {
  page: number;
  onPrevious?: () => void;
  onNext?: () => void;
  quiet?: boolean;
};

export function Pagination({ page, onPrevious, onNext, quiet }: Paging) {
  const { t } = useTranslation();
  const number = useRef<HTMLSpanElement>(null);
  const lastControl = useRef<HTMLButtonElement>(null);
  const Action = quiet ? QuietAction : "button";
  useLayoutEffect(() => {
    if (lastControl.current && !lastControl.current.isConnected) {
      if (document.activeElement === document.body) number.current?.focus();
      lastControl.current = null;
    }
  }, [onNext, onPrevious]);

  function turn(event: MouseEvent<HTMLButtonElement>, callback: () => void) {
    if (document.activeElement === event.currentTarget)
      lastControl.current = event.currentTarget;
    callback();
  }
  return (
    <nav
      className={styles.paging}
      aria-label={t("patterns:pagination")}
      data-quiet={quiet || undefined}
    >
      {onPrevious && (
        <Action type="button" onClick={(event) => turn(event, onPrevious)}>
          {t("patterns:previous")}
        </Action>
      )}
      <span aria-current="page" ref={number} tabIndex={-1}>
        {t("patterns:page", { page })}
      </span>
      {onNext && (
        <Action type="button" onClick={(event) => turn(event, onNext)}>
          {t("patterns:next")}
        </Action>
      )}
    </nav>
  );
}

type ListRow = {
  id: string;
  title: string;
  language?: string;
  depth?: number;
  stamp?: string;
  number?: string;
  description?: ReactNode;
  detail?: string;
  meta?: ReactNode;
  time?: ReactNode;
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
  layout = "standard",
  density = "regular",
  keyboardNavigation = false,
}: {
  label: string;
  rows: readonly ListRow[];
  selectedId?: string;
  onSelect?: (id: string) => void;
  paging?: Paging;
  state?: "loading" | "refreshing" | "ready";
  empty?: ReactNode;
  layout?: "standard" | "project" | "outline" | "scene";
  density?: "regular" | "compact";
  keyboardNavigation?: boolean;
}) {
  const { t } = useTranslation();
  const descriptionId = useId();
  const [focused, setFocused] = useState<string>();
  const entry = rows.some(({ id }) => id === focused)
    ? focused
    : (rows.find(({ id }) => id === selectedId) ?? rows[0])?.id;
  function handleKeys(event: KeyboardEvent<HTMLUListElement>) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return;
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    const choices = Array.from(
      event.currentTarget.querySelectorAll<HTMLButtonElement>(
        "button[data-list-choice]",
      ),
    );
    const index = choices.findIndex((choice) => choice === event.target);
    if (index === -1) return;
    event.preventDefault();
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? choices.length - 1
          : index + (event.key === "ArrowUp" ? -1 : 1);
    choices[next]?.focus();
  }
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
          <ul
            className={styles.list}
            role="list"
            data-layout={layout}
            data-density={density}
            onKeyDown={keyboardNavigation ? handleKeys : undefined}
          >
            {rows.map((row, index) => (
              <li
                className={styles.listRow}
                key={row.id}
                data-selected={row.id === selectedId || undefined}
              >
                {layout === "scene" && (
                  <span className={styles.listNumber}>{row.number}</span>
                )}
                {row.stamp && (
                  <CardStamp compact={density === "compact"}>
                    {row.stamp}
                  </CardStamp>
                )}
                <div className={styles.listContent}>
                  {onSelect ? (
                    <button
                      type="button"
                      className={styles.listTitle}
                      lang={row.language}
                      aria-current={row.id === selectedId || undefined}
                      aria-describedby={
                        keyboardNavigation
                          ? [
                              row.description
                                ? descriptionId + "-" + index
                                : undefined,
                              row.detail
                                ? descriptionId + "-detail-" + index
                                : undefined,
                            ]
                              .filter(Boolean)
                              .join(" ") || undefined
                          : undefined
                      }
                      data-list-choice={keyboardNavigation || undefined}
                      tabIndex={
                        keyboardNavigation
                          ? row.id === entry
                            ? 0
                            : -1
                          : undefined
                      }
                      onFocus={
                        keyboardNavigation
                          ? () => setFocused(row.id)
                          : undefined
                      }
                      onClick={() => onSelect(row.id)}
                    >
                      {layout === "outline" && row.depth ? (
                        <>
                          {Array.from({ length: row.depth }, (_, level) => (
                            <span
                              key={level}
                              className={styles.listIndent}
                              aria-hidden="true"
                            />
                          ))}
                          <span>{row.title}</span>
                        </>
                      ) : (
                        row.title
                      )}
                    </button>
                  ) : (
                    <p className={styles.listTitle} lang={row.language}>
                      {row.title}
                    </p>
                  )}
                  {row.description && (
                    <div
                      className={styles.listMeta}
                      id={
                        keyboardNavigation
                          ? descriptionId + "-" + index
                          : undefined
                      }
                    >
                      {row.description}
                    </div>
                  )}
                  {row.detail && (
                    <div
                      className={styles.listDetail}
                      id={descriptionId + "-detail-" + index}
                    >
                      {row.detail}
                    </div>
                  )}
                </div>
                {(row.time || row.meta || row.actions) && (
                  <div className={styles.listEnd}>
                    {row.time && (
                      <span className={styles.rowTime}>{row.time}</span>
                    )}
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
  widthPercent?: number;
};

export function DataTable<Row>({
  caption,
  captionStyle = "default",
  rowHeaderWeight = "bold",
  verticalAlign = "top",
  columns,
  rows,
  rowId,
  state = "ready",
  empty,
  compact,
  hideCaption,
}: {
  caption: string;
  captionStyle?: "default" | "section" | "hidden";
  rowHeaderWeight?: "bold" | "normal";
  verticalAlign?: "top" | "middle";
  columns: readonly Column<Row>[];
  rows: readonly Row[];
  rowId: (row: Row) => string;
  state?: "loading" | "refreshing" | "ready";
  empty?: ReactNode;
  compact?: boolean;
  hideCaption?: boolean;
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
        data-compact={compact || undefined}
        data-row-header-weight={rowHeaderWeight}
        data-vertical-align={verticalAlign}
        aria-busy={state === "refreshing" || undefined}
      >
        <caption
          data-style={captionStyle}
          data-visually-hidden={hideCaption || undefined}
        >
          <span>{caption}</span>
        </caption>
        {columns.some((column) => column.widthPercent !== undefined) && (
          <colgroup>
            {columns.map((column) => (
              <col
                key={column.id}
                width={
                  column.widthPercent === undefined
                    ? undefined
                    : `${column.widthPercent}%`
                }
              />
            ))}
          </colgroup>
        )}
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

export function ReadOnlyList(
  props: Omit<Parameters<typeof SelectionList>[0], "selectedId" | "onSelect">,
) {
  return <SelectionList {...props} />;
}

export function LabelValueList({
  items,
}: {
  items: readonly { id: string; label: string; value: ReactNode }[];
}) {
  return (
    <dl className={styles.labelValueList}>
      {items.map((item) => (
        <div key={item.id}>
          <dt>{item.label}</dt>
          <dd>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
