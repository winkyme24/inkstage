import { copyText } from "../../shared/browser";
import {
  cacheVersionedRecord,
  keepNewestRevision,
} from "../../shared/record-cache";
import { QuietAction, PrimaryAction, QuietLink } from "../../shared/Actions";
import { useQueries, useQueryClient } from "@tanstack/react-query";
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
  isPlaceCycle,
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

function isReferenceField(key: string) {
  return key === "data.parent_place_id" || key === "data.initial_holder_id";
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
  const [saving, setSaving] = useState(false);
  const creatingRequest = useRef(false);
  const retryApproved = useRef(false);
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
    versioned: !creating,
    missingIsDeleted: !creating,
    reviewUnknown: async () => (retryApproved.current ? "retry" : undefined),
    async load() {
      if (creating) {
        void cache.invalidateQueries({ queryKey: cardKeys.all(projectId) });
        return blankCard(projectId);
      }
      return cache.fetchQuery({
        queryKey: cardKeys.detail(projectId, resourceId),
        structuralSharing: keepNewestRevision,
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
      cacheVersionedRecord(cache, cardKeys.detail(projectId, saved.id), saved);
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
      if (isPlaceCycle(failure))
        errors["data.parent_place_id"] = t("cards:parentCycle");
      return errors;
    },
  });
  const { base, draft, status, stored } = editor;
  const conflict = editor.conflict.current;
  const get = (field: string) => editor.values[field] ?? null;
  const kind = kinds.find((kind) => kind === get("kind")) ?? base.kind;
  const changed = Object.keys(changedCardFields(base, draft?.fields ?? {}));
  const unfinished = incompleteRows(draft?.fields ?? {}, base);
  const lockedKind = changed.some(
    (field) =>
      field.startsWith("data.") ||
      ["provenance", "sources", "secret"].includes(field),
  );
  const uncertainCreation = creating && Boolean(draft?.retryRequired);
  const ready =
    changed.some((field) => field !== "note") &&
    !saving &&
    !unfinished &&
    (!creating || Boolean(string(get("name")).trim()));
  const canSave = ready && !uncertainCreation;

  function update(field: string, value: DraftValue) {
    const next = typeof value === "string" ? clean(value) : value;
    if (next !== value) setControlsRemoved(true);
    editor.update(field, next);
  }

  async function save(retryCreation = false) {
    if (!ready || (uncertainCreation && !retryCreation)) return;
    if (creatingRequest.current) return;
    creatingRequest.current = true;
    retryApproved.current = creating && uncertainCreation && retryCreation;
    setSaving(true);
    try {
      if (!creating) {
        await editor.save();
        return;
      }
      const result = await editor.flushDraft();
      if (result.status === "confirmed" && result.record.id !== newCard)
        onSaved(result.record);
    } finally {
      creatingRequest.current = false;
      retryApproved.current = false;
      setSaving(false);
    }
  }

  const entries = Object.entries(draft?.fields ?? {});
  const compared = conflict && conflict !== "deleted" ? conflict : undefined;
  const comparisonIds = new Set<string>();
  if (compared && editor.conflict.open) {
    for (const [key, value] of entries) {
      for (const candidate of [value, fieldValue(compared, key)]) {
        if (key === "data.relations") {
          for (const relation of rows(candidate)) {
            const id = string(relation.entity_id);
            if (id && !relation.missing) comparisonIds.add(id);
          }
        } else if (isReferenceField(key) && string(candidate)) {
          comparisonIds.add(string(candidate));
        }
      }
    }
  }
  const referenceIds = [...comparisonIds];
  const references = useQueries({
    queries: referenceIds.map((id) => ({
      queryKey: cardKeys.detail(projectId, id),
      structuralSharing: keepNewestRevision,
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        loadCard(api, projectId, id, signal),
    })),
  });
  const names = new Map(
    referenceIds.map((id, index) => [
      id,
      references[index]?.data?.name ??
        (references[index]?.isError ? t("cards:missing") : t("common:loading")),
    ]),
  );
  const name = (id: unknown, missing?: unknown) =>
    string(id)
      ? missing
        ? t("cards:missing")
        : (names.get(string(id)) ?? "")
      : "";
  function comparisonValue(key: string, value: unknown) {
    if (key === "data.relations")
      return rows(value)
        .map((rel) =>
          [name(rel.entity_id, rel.missing), string(rel.label)]
            .filter(Boolean)
            .join(" · "),
        )
        .join("\n");
    return isReferenceField(key) ? name(value) : displayValue(value);
  }

  async function copyDraft() {
    try {
      await copyText(
        entries
          .map(
            ([key, value]) =>
              `${labels[key] ?? t("cards:details")}\n${displayValue(value)}`,
          )
          .join("\n\n"),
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
        <h1
          data-card-heading={card.id}
          tabIndex={-1}
          lang={creating ? undefined : language}
        >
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
      {!draft && <DraftRecovery {...editor.recovery} />}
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
      {uncertainCreation ? (
        <Notice
          tone="warning"
          action={
            <div className={styles.inline}>
              <QuietLink
                to={`/p/${projectId}/cards`}
                target="_blank"
                rel="noopener"
              >
                {t("cards:checkCardList")}
              </QuietLink>
              <QuietAction type="button" onClick={() => void copyDraft()}>
                {t("cards:copyAllText")}
              </QuietAction>
            </div>
          }
        >
          {t("cards:checkCreation")}
        </Notice>
      ) : (
        status.state === "failed" && (
          <Notice tone="warning">{status.reason}</Notice>
        )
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
              editor.cancel.request();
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
        {uncertainCreation && (
          <QuietAction
            type="button"
            disabled={!ready}
            onClick={() => void save(true)}
          >
            {t("cards:createAnyway")}
          </QuietAction>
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
        open={editor.cancel.open}
        onOpenChange={(open) => {
          if (!open) editor.cancel.close();
        }}
        failed={discardFailed}
        onDiscard={() => {
          if (!editor.cancel.discard()) {
            setDiscardFailed(true);
            return false;
          }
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
        conflict &&
        editor.conflict.open && (
          <ConflictDialog
            title={t("cards:conflictTitle", { name: conflict.name })}
            fields={entries.map(([key, value]) => ({
              label: labels[key] ?? t("cards:details"),
              mine: comparisonValue(key, value),
              current: comparisonValue(key, fieldValue(conflict, key)),
            }))}
            lang={language}
            onClose={editor.conflict.close}
            keepMine={async () => {
              if (!(await editor.conflict.resolve()))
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
