import { useMemo, useRef } from "react";
import type { KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import { PinMark, StateMark } from "../../shared/VisualPieces";
import type { TreeNode } from "./outline-data";
import type { MoveDirection } from "./structure";
import styles from "./OutlineTree.module.css";

type Row = { node: TreeNode; level: number; position: number; size: number };
export function visibleRows(
  nodes: TreeNode[],
  closed: ReadonlySet<string>,
  level = 1,
): Row[] {
  return nodes.flatMap((node, index) => [
    { node, level, position: index + 1, size: nodes.length },
    ...(closed.has(node.id)
      ? []
      : visibleRows(node.children, closed, level + 1)),
  ]);
}

export type EditTarget = "title" | "body";
export function rowId(id: string) {
  return "outline-row-" + id;
}

export function OutlineTree({
  nodes,
  label,
  selected,
  closed,
  toggle,
  select,
  language,
  shortcut,
  range,
  unplaced,
  failed = [],
}: {
  nodes: TreeNode[];
  label: string;
  selected?: string;
  closed: ReadonlySet<string>;
  toggle: (id: string) => void;
  select: (id: string, edit?: EditTarget) => void;
  language: string;
  shortcut?: (id: string, action: MoveDirection | "after" | "under") => void;
  range?: ReadonlyMap<string, "start" | "between" | "end">;
  unplaced?: boolean;
  failed?: readonly string[];
}) {
  const { t } = useTranslation();
  const rows = useMemo(() => visibleRows(nodes, closed), [nodes, closed]);
  const items = useRef(new Map<string, HTMLElement>());
  const focused = useRef<string>(undefined);
  const failedIds = useMemo(() => new Set(failed), [failed]);
  const tabStop =
    rows.find(({ node }) => node.id === focused.current)?.node.id ??
    rows.find(({ node }) => node.id === selected)?.node.id ??
    rows[0]?.node.id;

  function focus(id?: string | null) {
    if (id) items.current.get(id)?.focus();
  }

  function handleKey(
    event: KeyboardEvent<HTMLDivElement>,
    row: Row,
    index: number,
  ) {
    if (event.nativeEvent.isComposing || event.keyCode === 229 || event.metaKey)
      return;
    const { node } = row;
    if (event.ctrlKey || event.altKey) {
      const moves = {
        ArrowUp: "up",
        ArrowDown: "down",
        ArrowRight: "in",
        ArrowLeft: "out",
      } as const;
      const action =
        event.ctrlKey && !event.altKey && event.key === "Enter"
          ? event.shiftKey
            ? "under"
            : "after"
          : event.altKey && !event.ctrlKey
            ? moves[event.key as keyof typeof moves]
            : undefined;
      if (action && shortcut && !event.repeat) {
        event.preventDefault();
        shortcut(node.id, action);
      }
      return;
    }
    switch (event.key) {
      case "ArrowDown":
        focus(rows[index + 1]?.node.id);
        break;
      case "ArrowUp":
        focus(rows[index - 1]?.node.id);
        break;
      case "Home":
        focus(rows[0]?.node.id);
        break;
      case "End":
        focus(rows.at(-1)?.node.id);
        break;
      case "ArrowRight":
        if (node.children.length) {
          if (closed.has(node.id)) toggle(node.id);
          else focus(node.children[0]?.id);
        }
        break;
      case "ArrowLeft":
        if (node.children.length && !closed.has(node.id)) toggle(node.id);
        else focus(node.parent_id);
        break;
      case "Enter":
        select(node.id, "body");
        break;
      case "F2":
        select(node.id, "title");
        break;
      case " ":
        if (node.children.length) toggle(node.id);
        else select(node.id);
        break;
      default:
        return;
    }
    event.preventDefault();
  }

  return (
    <div
      role="tree"
      aria-label={label}
      className={styles.tree}
      data-unplaced={unplaced || undefined}
    >
      {rows.map((row, index) => {
        const { node } = row;
        const branch = node.children.length > 0;
        return (
          <div
            key={node.id}
            ref={(element) => {
              if (element) items.current.set(node.id, element);
              else items.current.delete(node.id);
            }}
            role="treeitem"
            id={rowId(node.id)}
            className={styles.row}
            tabIndex={node.id === tabStop ? 0 : -1}
            aria-selected={node.id === selected}
            aria-level={row.level}
            aria-setsize={row.size}
            aria-posinset={row.position}
            aria-expanded={branch ? !closed.has(node.id) : undefined}
            data-state={node.state}
            data-range={range?.get(node.id)}
            onFocus={(event) => {
              const previous = items.current.get(
                focused.current ?? tabStop ?? "",
              );
              if (previous && previous !== event.currentTarget)
                previous.tabIndex = -1;
              event.currentTarget.tabIndex = 0;
              focused.current = node.id;
            }}
            onClick={(event) => {
              if (
                event.target instanceof Element &&
                event.target.closest("[data-branch]")
              )
                toggle(node.id);
              else select(node.id);
            }}
            onKeyDown={(event) => handleKey(event, row, index)}
          >
            {range?.has(node.id) && (
              <span className={styles.rangeLine} aria-hidden="true" />
            )}
            {branch && (
              <span className={styles.branch} aria-hidden="true" data-branch>
                {closed.has(node.id) ? "›" : "⌄"}
              </span>
            )}
            <span className={styles.titleGroup}>
              <span className={styles.title} lang={language}>
                {node.title}
              </span>
              {node.pinned && <PinMark />}
            </span>
            {node.origin_item_id && (
              <span aria-label={t("outline:adopted")}>✓</span>
            )}
            <StateMark state={node.state} />
            {failedIds.has(node.id) && (
              <span className={styles.draftMark}>
                {t("outline:failedMark")}
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}
