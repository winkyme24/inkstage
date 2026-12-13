import { useId, useLayoutEffect, useRef, useState } from "react";
import type { ComponentProps, KeyboardEvent, MouseEvent } from "react";
import { useTranslation } from "react-i18next";
import type { components } from "../api/schema";
import { Pagination } from "./Collection";
import { Field } from "./Fields";
import { Notice } from "./Notice";
import styles from "./CardPicker.module.css";

export type CardPickerKind = components["schemas"]["EntityKind"];

export type CardPickerCard = {
  id: string;
  kind: CardPickerKind;
  name: string;
  missing?: false;
};

export type CardPickerSelection =
  | CardPickerCard
  | { id: string; kind?: CardPickerKind; name?: string; missing: true };

type CardPickerProps = {
  label: string;
  query: string;
  onQueryChange: (query: string) => void;
  results: readonly CardPickerCard[];
  selected: readonly CardPickerSelection[];
  onSelectionChange: (selection: CardPickerSelection[]) => void;
  maxSelections: number;
  paging?: ComponentProps<typeof Pagination>;
  state?: "loading" | "refreshing" | "ready";
  error?: { message: string; retry?: () => void };
  onCreate?: () => void;
};

const kinds = [
  "character",
  "place",
  "faction",
  "item",
  "lore",
] as const satisfies readonly CardPickerKind[];

export function CardPicker({
  label,
  query,
  onQueryChange,
  results,
  selected,
  onSelectionChange,
  maxSelections,
  paging,
  state = "ready",
  error,
  onCreate,
}: CardPickerProps) {
  const { t } = useTranslation();
  const search = useRef<HTMLInputElement>(null);
  const resultsPanel = useRef<HTMLDivElement>(null);
  const lastResult = useRef<HTMLButtonElement>(null);
  const composing = useRef(false);
  const pendingQuery = useRef(query);
  const [compositionDraft, setCompositionDraft] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string>();
  const limitMessage = useId();
  const atLimit = selected.length >= maxSelections;
  const selectedIds = new Set(selected.map(({ id }) => id));
  const groups = kinds
    .map((kind) => ({
      kind,
      cards: results.filter((result) => result.kind === kind),
    }))
    .filter(({ cards }) => cards.length > 0);
  const active = results.some(({ id }) => id === activeId)
    ? activeId
    : groups[0]?.cards[0]?.id;

  useLayoutEffect(() => {
    pendingQuery.current = query;
  }, [query]);

  useLayoutEffect(() => {
    if (lastResult.current && !lastResult.current.isConnected) {
      if (document.activeElement === document.body) search.current?.focus();
      lastResult.current = null;
    }
  }, [results, state]);

  function sendQuery(value: string) {
    if (value === pendingQuery.current) return;
    pendingQuery.current = value;
    onQueryChange(value);
  }

  function toggle(card: CardPickerCard) {
    if (selectedIds.has(card.id)) {
      onSelectionChange(selected.filter(({ id }) => id !== card.id));
    } else if (!atLimit) {
      onSelectionChange([...selected, card]);
    }
  }

  function remove(event: MouseEvent<HTMLButtonElement>, index: number) {
    const control = event.currentTarget;
    if (document.activeElement === control) {
      const row = control.closest("li");
      const neighbour = row?.nextElementSibling ?? row?.previousElementSibling;
      (neighbour?.querySelector("button") ?? search.current)?.focus();
    }
    onSelectionChange(selected.filter((_, position) => position !== index));
  }

  function resultKeys(event: KeyboardEvent<HTMLDivElement>) {
    if (
      event.nativeEvent.isComposing ||
      event.keyCode === 229 ||
      !["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)
    )
      return;
    const buttons = Array.from(
      event.currentTarget.querySelectorAll<HTMLButtonElement>(
        "[data-picker-result]",
      ),
    );
    const position = buttons.findIndex((button) => button === event.target);
    if (position < 0) return;
    event.preventDefault();
    if (event.key === "ArrowUp" && position === 0) search.current?.focus();
    else {
      const next =
        event.key === "Home"
          ? 0
          : event.key === "End"
            ? buttons.length - 1
            : position + (event.key === "ArrowUp" ? -1 : 1);
      buttons[next]?.focus();
    }
  }

  return (
    <fieldset className={styles.picker}>
      <legend>{label}</legend>
      <Field
        label={t("picker:search")}
        className={styles.search}
        control={(props) => (
          <div className={styles.searchControls}>
            <input
              {...props}
              type="search"
              ref={search}
              value={compositionDraft ?? query}
              onChange={(event) => {
                if (composing.current) setCompositionDraft(event.target.value);
                else sendQuery(event.target.value);
              }}
              onCompositionStart={(event) => {
                composing.current = true;
                setCompositionDraft(event.currentTarget.value);
              }}
              onCompositionEnd={(event) => {
                composing.current = false;
                setCompositionDraft(null);
                sendQuery(event.currentTarget.value);
              }}
              onKeyDown={(event) => {
                // A search belongs to the picker, even when it sits in a form.
                if (event.key === "Enter") event.preventDefault();
                if (
                  event.key === "ArrowDown" &&
                  !composing.current &&
                  !event.nativeEvent.isComposing &&
                  event.keyCode !== 229
                ) {
                  const first =
                    resultsPanel.current?.querySelector<HTMLButtonElement>(
                      "[data-picker-result]",
                    );
                  if (first) {
                    event.preventDefault();
                    first.focus();
                  }
                }
              }}
            />
            {query && (
              <button
                type="button"
                onClick={() => {
                  composing.current = false;
                  setCompositionDraft(null);
                  sendQuery("");
                  search.current?.focus();
                }}
              >
                {t("patterns:clearSearch")}
              </button>
            )}
          </div>
        )}
      />

      <div
        ref={resultsPanel}
        onKeyDown={resultKeys}
        aria-busy={state === "refreshing" || undefined}
      >
        {state === "loading" && <p role="status">{t("common:loading")}</p>}
        {error && (
          <Notice
            tone="warning"
            action={
              error.retry && (
                <button type="button" onClick={error.retry}>
                  {t("common:retry")}
                </button>
              )
            }
          >
            {error.message}
          </Notice>
        )}
        {state !== "loading" &&
          groups.map(({ kind, cards }) => (
            <div key={kind} className={styles.group}>
              <div className={styles.kind}>
                {t(`common:codes.EntityKind.${kind}`)}
              </div>
              <ul
                className={styles.results}
                role="list"
                aria-label={t(`common:codes.EntityKind.${kind}`)}
              >
                {cards.map((card) => (
                  <li key={card.id}>
                    <button
                      type="button"
                      data-picker-result
                      tabIndex={active === card.id ? 0 : -1}
                      aria-pressed={selectedIds.has(card.id)}
                      aria-disabled={
                        atLimit && !selectedIds.has(card.id) ? true : undefined
                      }
                      aria-describedby={
                        atLimit && !selectedIds.has(card.id)
                          ? limitMessage
                          : undefined
                      }
                      onFocus={(event) => {
                        setActiveId(card.id);
                        lastResult.current = event.currentTarget;
                      }}
                      onClick={() => toggle(card)}
                    >
                      {selectedIds.has(card.id) && (
                        <span aria-hidden="true">✓ </span>
                      )}
                      {card.name}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        {state === "ready" && !error && results.length === 0 && (
          <p role="status">{t("picker:noResults")}</p>
        )}
        {paging && <Pagination {...paging} />}
      </div>

      <div className={styles.selection}>
        <p role="status">
          {t("picker:selectionCount", {
            selected: selected.length,
            limit: maxSelections,
          })}
          {atLimit && (
            <span id={limitMessage}> {t("picker:limitReached")}</span>
          )}
        </p>
        {selected.length > 0 && (
          <ul
            aria-label={t("picker:selectedCards")}
            className={styles.chips}
            role="list"
          >
            {selected.map((card, index) => {
              const title = card.name || card.id;
              return (
                <li key={card.id}>
                  <span>
                    {title}
                    {card.missing && (
                      <span className={styles.missing}>
                        {" "}
                        {t("picker:missing")}
                      </span>
                    )}
                  </span>
                  <button
                    type="button"
                    aria-label={t("picker:remove", { title })}
                    onClick={(event) => remove(event, index)}
                  >
                    <span aria-hidden="true">×</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {onCreate && (
          <button type="button" disabled={atLimit} onClick={onCreate}>
            {t("picker:create")}
          </button>
        )}
      </div>
    </fieldset>
  );
}
