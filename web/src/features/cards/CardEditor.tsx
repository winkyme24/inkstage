import { QuietAction, PrimaryAction } from "../../shared/Actions";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { ConfirmDraftDiscard, DraftRecovery } from "../../shared/DraftRecovery";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import type {
  DraftScope,
  DraftStore,
  DraftValue,
} from "../../shared/draft-store";
import { CardFields, useCardLabels } from "./CardFields";
import {
  blankCard,
  cardFields,
  changedCardFields,
  clean,
  displayValue,
  failureMessage,
  fieldValue,
  incompleteRows,
  kinds,
  loadCard,
  mergeCard,
  newCard,
  rows,
  saveCard,
  string,
} from "./card-data";
import type { Card } from "./card-data";
import { cardKeys } from "./keys";
import styles from "./Cards.module.css";

const revision = (card: Card) => card.revision;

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
  const confirmed = useRef<Card | undefined>(undefined);
  const [saving, setSaving] = useState(false);
  const [discardFailed, setDiscardFailed] = useState(false);
  const [copyError, setCopyError] = useState("");
  const [controlsRemoved, setControlsRemoved] = useState(false);
  const { projectId, resourceId } = scope;
  const creating = resourceId === newCard;
  const editor = useDraftedRecord({
    store,
    scope,
    record: card,
    fields: cardFields,
    revision,
    merge: mergeCard,
    title: (fields) => string(fields.name) || card.name || t("cards:newCard"),
    automatic: false,
    async load() {
      if (creating) {
        void cache.invalidateQueries({ queryKey: cardKeys.all(projectId) });
        return blankCard(projectId);
      }
      return cache.fetchQuery({
        queryKey: cardKeys.detail(projectId, resourceId),
        staleTime: 0,
        queryFn: ({ signal }) => loadCard(api, projectId, resourceId, signal),
      });
    },
    async write(draft, conflict) {
      const saved = await saveCard(
        api,
        draft,
        conflict ?? editor.base,
        conflict?.revision,
      );
      confirmed.current = saved;
      cache.setQueryData(cardKeys.detail(projectId, saved.id), saved);
      return saved;
    },
    onSaved: () => {
      setControlsRemoved(false);
      void cache.invalidateQueries({ queryKey: cardKeys.all(projectId) });
    },
    describeError: (failure) =>
      failureMessage(failure, t("cards:requestFailed")),
    errorFields(failure, draft) {
      if (!(failure instanceof ApiError)) return {};
      const indexed = [
        ...rows(draft.fields["data.relations"]).flatMap((_, index) => [
          `data.relations.${index}.entity_id`,
          `data.relations.${index}.label`,
        ]),
        ...rows(draft.fields.sources).flatMap((_, index) => [
          `sources.${index}.title`,
          `sources.${index}.locator`,
          `sources.${index}.url`,
        ]),
      ];
      const errors = fieldErrors(failure, i18n, [
        ...Object.keys(labels),
        ...indexed,
      ]);
      for (const field of indexed) {
        if (field.endsWith(".url") && errors[field])
          errors[field] = t("cards:sourceUrlError");
      }
      if (
        Array.isArray(failure.params.errors) &&
        failure.params.errors.some(
          (entry) =>
            entry?.field === "body.data.parent_place_id" &&
            entry?.type === "reference_cycle",
        )
      )
        errors["data.parent_place_id"] = t("cards:parentCycle");
      return errors;
    },
  });
  const { base, draft, status, conflict, stored } = editor;
  const get = (field: string) => editor.values[field] ?? null;
  const kind = kinds.find((kind) => kind === get("kind")) ?? base.kind;
  const changed = Object.keys(changedCardFields(base, draft?.fields ?? {}));
  const unfinished = incompleteRows(draft?.fields ?? {}, base);
  const lockedKind = changed.some(
    (field) =>
      field.startsWith("data.") ||
      ["provenance", "sources", "secret"].includes(field),
  );
  const canSave =
    changed.some((field) => field !== "note") &&
    !saving &&
    !unfinished &&
    (!creating ||
      (Boolean(string(get("name")).trim()) && !draft?.retryRequired));

  function update(field: string, value: DraftValue) {
    const next = typeof value === "string" ? clean(value) : value;
    if (next !== value) setControlsRemoved(true);
    editor.update(field, next);
  }

  async function save() {
    if (!canSave) return;
    setSaving(true);
    try {
      if ((await editor.save()) && creating && confirmed.current)
        onSaved(confirmed.current);
    } finally {
      setSaving(false);
    }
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
      {...editor.fieldEvents}
      onKeyDown={(event) => {
        if (
          !(
            event.target instanceof Node &&
            event.currentTarget.contains(event.target)
          ) ||
          event.nativeEvent.isComposing ||
          event.keyCode === 229
        )
          return;
        if (
          (event.ctrlKey || event.metaKey) &&
          event.key.toLowerCase() === "s"
        ) {
          event.preventDefault();
          if (!event.repeat) void save();
        }
      }}
    >
      <header className={styles.heading}>
        <h1 lang={creating ? undefined : language}>
          {creating ? t("cards:newCard") : base.name}
        </h1>
        <div className={styles.meta}>
          {!creating && (
            <>
              <span>{t(`common:codes.EntityKind.${kind}`)}</span>
              <span aria-hidden="true">&#183;</span>
              <span>{t("cards:revision", { revision: base.revision })}</span>
            </>
          )}
          {(!creating || draft || saving) && (
            <span
              role="status"
              className={styles.saveStatus}
              data-saved={!draft && !saving}
            >
              {saving ? (
                t("patterns:saving")
              ) : draft ? (
                stored ? (
                  t("cards:localDraft")
                ) : (
                  t("patterns:unsaved")
                )
              ) : (
                <>
                  <span aria-hidden="true">&#10003;</span>
                  {t("patterns:saved")}
                </>
              )}
            </span>
          )}
          {!creating && (
            <QuietAction
              destructive
              type="button"
              disabled={saving || !stored}
              onClick={() => onDelete(base)}
            >
              {t("cards:delete")}
            </QuietAction>
          )}
        </div>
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
      {!draft && (
        <DraftRecovery
          candidates={editor.candidates}
          currentTab={store.tabId}
          owner={editor.owner}
          openDraft={editor.openDraft}
          discardSource={editor.discardSource}
        />
      )}
      <fieldset className={styles.editFields} disabled={creating && saving}>
        {creating && (
          <Field
            className={styles.field}
            label={t("cards:kind")}
            hint={lockedKind ? t("cards:lockedKind") : undefined}
            control={(props) => (
              <select
                {...props}
                value={kind}
                disabled={lockedKind}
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
          project={projectId}
          kind={kind}
          cardId={base.id}
          get={get}
          change={update}
          errors={editor.errors}
        />
      </fieldset>
      {unfinished && <Notice>{t("cards:finishRows")}</Notice>}
      {status.state === "failed" && (
        <Notice tone="warning">
          {creating && draft?.retryRequired
            ? t("cards:checkCreation")
            : status.reason}
        </Notice>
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
            onClick={() => {
              setDiscardFailed(false);
              editor.setConfirmCancel(true);
            }}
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
          disabled={!canSave}
          onClick={() => void save()}
        >
          {t("patterns:save")}
        </PrimaryAction>
      </footer>
      <ConfirmDraftDiscard
        open={editor.confirmCancel}
        onOpenChange={editor.setConfirmCancel}
        failed={discardFailed}
        onDiscard={() => {
          if (!editor.discard()) {
            setDiscardFailed(true);
            return false;
          }
          editor.setConfirmCancel(false);
        }}
      />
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
            onClose={() => editor.setConflict(undefined)}
            keepMine={async () => {
              if (!(await editor.save(true, conflict)))
                throw new Error(t("cards:requestFailed"));
            }}
            keepCurrent={() => {
              if (!editor.discard(conflict))
                throw new Error(t("cards:discardFailed"));
            }}
          />
        )
      )}
    </article>
  );
}
