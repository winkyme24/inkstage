import { QuietAction, PrimaryAction } from "../../shared/Actions";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { isConfirmedDraftRefusal } from "../../shared/draft-store";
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
  savedCard,
  string,
  writeCardDraft,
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
    store.list(scope.accountId, scope),
  );
  const [draft, setDraft] = useState(() =>
    candidates.find((entry) => entry.tabId === store.tabId),
  );
  const current = useRef(draft);
  const [stored, setStored] = useState(() => !draft || store.isStored(draft));
  const [saving, setSaving] = useState(false);
  const pending = useRef(false);
  const composing = useRef(false);
  const remoteRevision = useRef(0);
  const [blocked, setBlocked] = useState(
    Boolean(draft?.retryRequired || draft?.failed),
  );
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

  useEffect(
    () =>
      store.subscribe((event) => {
        if (event.draft.tabId !== store.tabId) return;
        const own = current.current;
        const key = cardKeys.detail(scope.projectId, scope.resourceId);
        if (event.kind === "remote" && own?.version === event.draft.version) {
          if (scope.resourceId !== newCard) {
            remoteRevision.current = Math.max(
              remoteRevision.current,
              event.revision,
            );
            void cache.invalidateQueries({ queryKey: key, exact: true });
          }
          return;
        }
        if (event.kind === "failed" && own?.version === event.draft.version) {
          current.current = event.draft;
          setDraft(event.draft);
          setStored(store.isStored(event.draft));
          setBlocked(true);
          return;
        }
        if (
          event.kind !== "saved" ||
          !own ||
          (own.version !== event.draft.version &&
            own.version !== event.previousVersion)
        )
          return;
        const cached = cache.getQueryData<Card>(key);
        const confirmed =
          savedCard(event.draft) ??
          (cached?.revision === event.revision ? cached : undefined);
        if (!confirmed) return;
        let remaining = event.current;
        if (remaining && scope.resourceId === newCard) {
          const original = remaining;
          const target = { ...scope, resourceId: confirmed.id };
          const moved = store.write(
            target,
            confirmed.revision,
            original.title,
            original.fields,
          );
          remaining = moved.draft;
          // A save remains in flight until after its listeners return.
          if (moved.stored) window.setTimeout(() => store.discard(original), 0);
        }
        current.current = remaining;
        setDraft(remaining);
        setStored(!remaining || store.isStored(remaining));
        setBase(confirmed);
        setBlocked(Boolean(remaining?.retryRequired || remaining?.failed));
        setSavedNotice(!remaining);
        setCandidates(store.list(scope.accountId, scope));
        setError("");
        setErrors({});
        setControlsRemoved(false);
        setConflict(undefined);
        cache.setQueryData(
          cardKeys.detail(scope.projectId, confirmed.id),
          confirmed,
        );
        void cache.invalidateQueries({
          queryKey: cardKeys.all(scope.projectId),
        });
        if (scope.resourceId === newCard) onSaved(confirmed);
      }, scope),
    [cache, onSaved, scope, store],
  );

  useEffect(() => {
    const snapshot = current.current;
    const remotelySaved =
      remoteRevision.current > 0 && card.revision >= remoteRevision.current;
    if (
      snapshot &&
      (snapshot.retryRequired || remotelySaved) &&
      card.revision > snapshot.revision &&
      Object.entries(snapshot.fields).every(([field, value]) =>
        equal(fieldValue(card, field), value),
      )
    ) {
      store.acknowledge(snapshot, card.revision);
    }
    if (remotelySaved) remoteRevision.current = 0;
  }, [card, store]);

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
      if (current.current && !store.discard(current.current)) {
        setError(t("cards:discardFailed"));
        return;
      }
      publish();
    } else {
      if (current.current?.failed && !current.current.retryRequired)
        setBlocked(false);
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
  }

  async function save(manual: boolean, replacement?: Card) {
    const snapshot = current.current;
    if (
      !snapshot ||
      pending.current ||
      composing.current ||
      (!manual &&
        (blocked ||
          creating ||
          snapshot.retryRequired ||
          store.isFlushing())) ||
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
      await store.save(snapshot, () =>
        writeCardDraft(
          api,
          snapshot,
          replacement ?? base,
          replacement?.revision,
        ),
      );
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
      }
      if (!isConfirmedDraftRefusal(failure)) {
        if (!creating) await latest().catch(() => undefined);
        else
          void cache.invalidateQueries({
            queryKey: cardKeys.all(scope.projectId),
          });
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
    publish(
      store.write(
        scope,
        candidate.revision,
        candidate.title,
        candidate.fields,
        candidate.retryRequired,
      ).draft,
    );
    setBlocked(true);
    setCandidates((previous) =>
      previous.filter((entry) => entry.version !== candidate.version),
    );
  }

  function discard(next = card) {
    if (current.current && !store.discard(current.current)) {
      setError(t("cards:discardFailed"));
      return false;
    }
    accept(next);
    return true;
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
      {!creating && blocked && draft && (
        <p className={styles.sideNote}>{t("drafts:autosavePaused")}</p>
      )}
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
            keepCurrent={() => {
              if (!discard(conflict)) throw new Error(t("cards:discardFailed"));
            }}
          />
        )
      )}
    </article>
  );
}
