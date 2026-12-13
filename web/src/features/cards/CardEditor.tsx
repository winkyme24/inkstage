import { QuietAction, PrimaryAction } from "../../shared/Actions";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import type {
  Draft,
  DraftScope,
  DraftStore,
  DraftValue,
} from "../../shared/draft-store";
import { CardFields, useCardLabels } from "./CardFields";
import {
  clean,
  displayValue,
  failureMessage,
  fieldValue,
  incompleteRows,
  kinds,
  loadCard,
  newCard,
  rows,
  saveCard,
  string,
} from "./card-data";
import type { Card } from "./card-data";
import { cardKeys } from "./keys";
import styles from "./Cards.module.css";

type Conflict = Card | "deleted";

function equal(left: unknown, right: unknown) {
  return JSON.stringify(left) === JSON.stringify(right);
}

export function CardEditor({
  card,
  scope,
  store,
  language,
  onSaved,
  onHistory,
  onDelete,
}: {
  card: Card;
  scope: DraftScope;
  store: DraftStore;
  language: string;
  onSaved: (card: Card) => void;
  onHistory: () => void;
  onDelete: (card: Card) => void;
}) {
  const { t, i18n } = useTranslation();
  const { labels } = useCardLabels();
  const api = useApi();
  const cache = useQueryClient();
  const [base, setBase] = useState(card);
  const [candidates, setCandidates] = useState(() =>
    store.list(scope.accountId, scope).sort((a, b) => b.revision - a.revision),
  );
  const [draft, setDraft] = useState(() =>
    candidates.find((entry) => entry.tabId === store.tabId),
  );
  const current = useRef(draft);
  const [stored, setStored] = useState(() => !draft || store.isStored(draft));
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const composing = useRef(false);
  const adopted = useRef<Draft | undefined>(undefined);
  const [blocked, setBlocked] = useState(Boolean(draft?.retryRequired));
  const [error, setError] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [controlsRemoved, setControlsRemoved] = useState(false);
  const [conflict, setConflict] = useState<Conflict>();
  const creating = base.id === newCard;
  const get = (field: string) =>
    draft?.fields[field] === undefined
      ? fieldValue(base, field)
      : draft.fields[field];
  const kind = kinds.find((kind) => kind === get("kind")) ?? base.kind;
  const edited = Boolean(
    draft && Object.keys(draft.fields).some((field) => field !== "note"),
  );
  const [copyError, setCopyError] = useState("");
  const [savedNotice, setSavedNotice] = useState(false);

  useEffect(() => {
    if (!current.current && !pending.current) setBase(card);
  }, [card]);

  function publish(next?: Draft) {
    current.current = next;
    setDraft(next);
    setStored(!next || store.isStored(next));
  }

  function update(field: string, value: DraftValue) {
    const next = typeof value === "string" ? clean(value) : value;
    if (next !== value) setControlsRemoved(true);
    const fields = { ...current.current?.fields };
    if (equal(next, fieldValue(base, field)) && !pending.current)
      delete fields[field];
    else fields[field] = next;
    setSavedNotice(false);
    if (!Object.keys(fields).length) {
      // Reverting the last edit is an explicit return to the saved value.
      if (current.current) store.discard(current.current);
      publish();
    } else {
      publish(
        store.write(
          scope,
          current.current?.revision ?? base.revision,
          string(fields.name) || base.name || t("cards:newCard"),
          fields,
        ).draft,
      );
    }
    setErrors((previous) => ({ ...previous, [field]: "" }));
  }

  async function latest() {
    return cache.fetchQuery({
      queryKey: cardKeys.detail(scope.projectId, scope.resourceId),
      staleTime: 0,
      queryFn: ({ signal }) =>
        loadCard(api, scope.projectId, scope.resourceId, signal),
    });
  }

  function accept(next: Card) {
    setBase(next);
    publish();
    setBlocked(false);
    setError("");
    setErrors({});
    setControlsRemoved(false);
    adopted.current = undefined;
  }

  function confirmed(next: Card, snapshot: Draft) {
    const live = current.current;
    if (adopted.current) store.discard(adopted.current);
    if (!live || live.version === snapshot.version) {
      accept(next);
      setSavedNotice(true);
      onSaved(next);
    } else {
      const changes = Object.fromEntries(
        Object.entries(live.fields).filter(
          ([field, value]) =>
            !equal(value, snapshot.fields[field]) &&
            !equal(value, fieldValue(next, field)),
        ),
      );
      if (Object.keys(changes).length) {
        const target = { ...scope, resourceId: next.id };
        const result = store.write(target, next.revision, live.title, changes);
        if (result.stored) store.discard(live);
        setBase(next);
        publish(result.draft);
        setBlocked(false);
        setError("");
        if (creating) onSaved(next);
      } else {
        store.discard(live);
        accept(next);
        setSavedNotice(true);
        onSaved(next);
      }
    }
    cache.setQueryData(cardKeys.detail(scope.projectId, next.id), next);
    void cache.invalidateQueries({ queryKey: cardKeys.all(scope.projectId) });
  }

  async function save(manual: boolean, replacement?: Card) {
    const snapshot = current.current;
    if (
      !snapshot ||
      pending.current ||
      composing.current ||
      (!manual && (blocked || creating || snapshot.retryRequired)) ||
      !Object.keys(snapshot.fields).some((field) => field !== "note")
    )
      return;
    if (incompleteRows(snapshot.fields)) {
      if (manual) setError(t("cards:finishRows"));
      return;
    }
    pending.current = true;
    setSaving(true);
    setError("");
    try {
      let next: Card | undefined;
      await store.save(snapshot, async () => {
        next = await saveCard(
          api,
          snapshot,
          replacement ?? base,
          replacement?.revision,
        );
      });
      if (next) confirmed(next, snapshot);
    } catch (failure) {
      setBlocked(true);
      setStored(store.isStored(snapshot));
      setError(failureMessage(failure, t("cards:requestFailed")));
      if (failure instanceof ApiError) {
        const relationFields = rows(get("data.relations")).flatMap(
          (_, index) => [
            `data.relations.${index}.entity_id`,
            `data.relations.${index}.label`,
          ],
        );
        setErrors(
          fieldErrors(failure, i18n, [
            ...Object.keys(labels),
            ...relationFields,
          ]),
        );
        if (failure.code === "revision_conflict" && !replacement) {
          try {
            const current = await latest();
            if (current) setConflict(current);
          } catch (refreshFailure) {
            if (
              refreshFailure instanceof ApiError &&
              refreshFailure.status === 404
            )
              setConflict("deleted");
            else
              setError(
                failureMessage(refreshFailure, t("cards:requestFailed")),
              );
          }
        } else if (failure.status === 404 && !creating) setConflict("deleted");
        else if (["network", "unexpected"].includes(failure.code)) {
          if (!creating) await latest().catch(() => undefined);
          else
            void cache.invalidateQueries({
              queryKey: cardKeys.all(scope.projectId),
            });
        }
      }
      if (replacement) throw failure;
    } finally {
      pending.current = false;
      setSaving(false);
    }
  }

  const autosave = useRef(() => void save(false));
  autosave.current = () => void save(false);
  useEffect(() => {
    if (!draft || creating || blocked) return;
    const timeout = window.setTimeout(() => autosave.current(), 2400);
    return () => window.clearTimeout(timeout);
  }, [draft, creating, blocked, saving]);

  function openDraft(candidate: Draft) {
    if (candidate.tabId !== store.tabId) adopted.current = candidate;
    publish(
      store.write(scope, candidate.revision, candidate.title, candidate.fields)
        .draft,
    );
    setBlocked(true);
    setCandidates((previous) =>
      previous.filter((entry) => entry.version !== candidate.version),
    );
  }

  function discard(next = card) {
    if (current.current) store.discard(current.current);
    if (adopted.current) store.discard(adopted.current);
    accept(next);
  }

  const comparison = Object.entries(draft?.fields ?? {}).map(
    ([key, value]) => ({
      label: labels[key] ?? t("cards:details"),
      mine: displayValue(value),
      current:
        conflict && conflict !== "deleted"
          ? displayValue(fieldValue(conflict, key))
          : "",
    }),
  );

  async function copyDraft() {
    try {
      await navigator.clipboard.writeText(
        comparison.map(({ label, mine }) => `${label}\n${mine}`).join("\n\n"),
      );
      setCopyError("");
    } catch {
      setCopyError(t("drafts:copyFailed"));
    }
  }

  return (
    <article
      className={styles.editor}
      onCompositionStart={() => {
        composing.current = true;
      }}
      onCompositionEnd={() => {
        composing.current = false;
      }}
      onBlur={(event) => {
        if (
          event.target instanceof HTMLInputElement ||
          event.target instanceof HTMLTextAreaElement
        )
          if (event.target.name !== "note") void save(false);
      }}
      onKeyDown={(event) => {
        if (
          !(
            event.target instanceof Node &&
            event.currentTarget.contains(event.target)
          ) ||
          composing.current ||
          event.nativeEvent.isComposing ||
          event.keyCode === 229
        )
          return;
        if (event.ctrlKey && event.key.toLowerCase() === "s") {
          event.preventDefault();
          if (!event.repeat) void save(true);
        }
      }}
    >
      <header className={styles.heading}>
        <h1 lang={creating ? undefined : language}>
          {creating ? t("cards:newCard") : base.name}
        </h1>
        {!creating && (
          <div className={styles.meta}>
            <span>{t(`common:codes.EntityKind.${kind}`)}</span>
            <span aria-hidden="true">·</span>
            <span>{t("cards:revision", { revision: base.revision })}</span>
            <span
              role="status"
              className={styles.saveStatus}
              data-saved={(!draft && !saving) || savedNotice}
            >
              {saving ? (
                t("patterns:saving")
              ) : draft ? (
                t("patterns:unsaved")
              ) : (
                <>
                  <span aria-hidden="true">✓ </span>
                  {t("patterns:saved")}
                </>
              )}
            </span>
            <QuietAction
              destructive

              type="button"
              disabled={saving || !stored}
              onClick={() => onDelete(base)}
            >
              {t("cards:delete")}
            </QuietAction>
          </div>
        )}
      </header>
      {!stored && (
        <Notice
          tone="warning"
          action={
            <button type="button" onClick={() => void copyDraft()}>
              {t("drafts:copy")}
            </button>
          }
        >
          {t("cards:draftNotStored")}
        </Notice>
      )}
      {copyError && <Notice tone="warning">{copyError}</Notice>}
      {controlsRemoved && <Notice>{t("cards:controlsRemoved")}</Notice>}
      {candidates
        .filter(
          (candidate) =>
            candidate.version !== draft?.version &&
            candidate.tabId !== store.tabId,
        )
        .map((candidate) => (
          <Notice
            key={candidate.version}
            action={
              <button
                type="button"
                disabled={Boolean(draft)}
                onClick={() => openDraft(candidate)}
              >
                {t("cards:openDraft")}
              </button>
            }
          >
            {t("cards:earlierWindow")}
          </Notice>
        ))}
      {creating && (
        <Field
          className={styles.field}
          label={t("cards:kind")}
          control={(props) => (
            <select
              {...props}
              value={kind}
              disabled={Object.keys(draft?.fields ?? {}).some(
                (field) =>
                  field.startsWith("data.") ||
                  ["provenance", "sources", "secret"].includes(field),
              )}
              onChange={(event) => update("kind", event.target.value)}
            >
              {kinds.map((code) => (
                <option key={code} value={code}>
                  {t(`common:codes.EntityKind.${code}`)}
                </option>
              ))}
            </select>
          )}
        />
      )}
      <CardFields
        project={scope.projectId}
        kind={kind}
        get={get}
        change={update}
        errors={errors}
      />
      {error && <Notice tone="warning">{error}</Notice>}
      <footer className={styles.footer}>
        {!creating && (
          <input
            aria-label={labels.note}
            lang={language}
            name="note"
            placeholder={labels.note}
            value={string(get("note"))}
            onChange={(event) => update("note", event.target.value)}
          />
        )}
        {draft && (
          <QuietAction
            type="button"
            disabled={saving}
            onClick={() => discard()}
          >
            {t("cards:discardDraft")}
          </QuietAction>
        )}
        {!creating && (
          <button
            type="button"
            onClick={onHistory}
            disabled={saving || !stored}
          >
            {t("cards:history")}
          </button>
        )}
        <PrimaryAction
          type="button"
          disabled={
            saving || !edited || (creating && !string(get("name")).trim())
          }
          onClick={() => void save(true)}
        >
          {t("patterns:save")}
        </PrimaryAction>
      </footer>
      {conflict === "deleted" ? (
        <Notice
          tone="warning"
          action={
            <button type="button" onClick={() => void copyDraft()}>
              {t("drafts:copy")}
            </button>
          }
        >
          {t("cards:deletedDraft")}
        </Notice>
      ) : (
        conflict && (
          <ConflictDialog
            fields={comparison}
            lang={language}
            onClose={() => setConflict(undefined)}
            keepMine={() => save(true, conflict)}
            keepCurrent={() => discard(conflict)}
          />
        )
      )}
    </article>
  );
}
