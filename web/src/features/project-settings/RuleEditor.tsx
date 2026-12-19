import { copyText } from "../../shared/browser";
import { cacheConfirmedRecord } from "../../shared/record-cache";
import { useQueryClient } from "@tanstack/react-query";
import { PrimaryAction, QuietAction, QuietLink } from "../../shared/Actions";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { DraftRecovery } from "../../shared/DraftRecovery";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import type { Draft, DraftStore } from "../../shared/draft-store";
import { isConfirmedDraftRefusal } from "../../shared/draft-store";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { visibleError } from "./editor-draft";
import { settingsKeys } from "./keys";
import {
  acceptedFields,
  applyEdits,
  checks,
  conflictingFields,
  fieldEdit,
  createRule,
  emptyRule,
  findRule,
  hasText,
  newRuleId,
  ruleFields,
  ruleResource,
  settingsPath,
  track,
  withoutRevision,
  writeRule,
} from "./settings-data";
import type { Edits, RuleFields } from "./settings-data";
import styles from "./Settings.module.css";

export function ruleScopeName(t: TFunction, scope: RuleFields["applies_to"]) {
  if (scope === "knowledge") return t("project-settings:scopeKnowledge");
  return scope
    ? t(`common:codes.ReviewCheck.${scope}`)
    : t("project-settings:allChecks");
}

export function RuleEditor({
  ruleId,
  initial,
  missing = false,
  store,
  close,
  refresh,
  saved,
  draftId,
}: {
  ruleId: string;
  initial: RuleFields;
  missing?: boolean;
  store: DraftStore;
  close: () => void;
  refresh: () => void;
  saved: (pendingRule?: string) => void;
  draftId?: string;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const { id, name, writing_language: language } = useProject();
  const { id: accountId } = useSignedInUser();
  const [pending, setPending] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [copied, setCopied] = useState(false);
  const [discardFailed, setDiscardFailed] = useState(false);
  const confirmedMissing = useRef(false);
  const saving = useRef(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const form = useRef<HTMLFormElement>(null);
  const textInput = useRef<HTMLTextAreaElement>(null);
  const composing = useRef(false);
  const accepted = useRef<Partial<RuleFields>>({});
  const created = useRef<string>(undefined);
  const scope = useMemo(
    () => ({
      accountId,
      projectId: id,
      resource: ruleResource,
      resourceId: draftId ?? ruleId,
    }),
    [accountId, id, ruleId, draftId],
  );
  const editor = useDraftedRecord<Edits<RuleFields>, RuleFields>({
    store,
    scope,
    record: initial,
    fields: track,
    revision: withoutRevision,
    versioned: false,
    missingIsDeleted: ruleId !== newRuleId,
    title: () => name,
    merge: applyEdits,
    automatic: false,
    deleted: missing,
    async load() {
      if (ruleId === newRuleId) return emptyRule;
      const latest = await findRule(api, id, ruleId);
      if (!latest)
        throw new ApiError(404, "not_found", t("project-settings:ruleGone"));
      return latest;
    },
    async write(draft, compared) {
      let confirmed;
      if (ruleId === newRuleId && !created.current) {
        const rule = await createRule(
          api,
          id,
          applyEdits(emptyRule, draft.fields),
        );
        created.current = rule.id;
        confirmed = ruleFields(rule);
      } else {
        confirmed = await writeRule(
          api,
          id,
          created.current ?? ruleId,
          draft.fields,
          compared,
          accepted.current,
        );
      }
      accepted.current = {
        ...accepted.current,
        ...acceptedFields(draft.fields, confirmed),
      };
      cacheConfirmedRecord(
        cache,
        settingsKeys.detail(id, created.current ?? ruleId),
        confirmed,
      );
      return confirmed;
    },
    describeError(error) {
      if (ruleId === newRuleId && !isConfirmedDraftRefusal(error))
        return t("project-settings:unknownCreate");
      return visibleError(error)?.message;
    },
    errorFields(error) {
      const failure = visibleError(error);
      return failure ? fieldErrors(failure, i18n, ["text", "applies_to"]) : {};
    },
    reviewUnknown: async () =>
      ruleId !== newRuleId || confirmedMissing.current ? "retry" : undefined,
    onSaved: refresh,
  });
  const value = applyEdits(editor.base, editor.values);
  const removed = missing || editor.conflict.current === "deleted";
  const conflict =
    editor.conflict.current === "deleted" ? undefined : editor.conflict.current;
  const unknownCreate =
    ruleId === newRuleId && !pending && Boolean(editor.draft?.retryRequired);
  const ready =
    !removed && !pending && Boolean(editor.draft) && hasText(value.text, 500);
  const errors = editor.errors;
  const scopeDescriptions = {
    all: t("project-settings:scopeAllHelp"),
    logic: t("project-settings:scopeLogicHelp"),
    setting: t("project-settings:scopeSettingHelp"),
    knowledge: t("project-settings:scopeKnowledgeHelp"),
    motive: t("project-settings:scopeMotiveHelp"),
    providence: t("project-settings:scopeProvidenceHelp"),
  };
  function scopeName(scope: RuleFields["applies_to"]) {
    return ruleScopeName(t, scope);
  }
  function update<Key extends keyof RuleFields>(
    field: Key,
    value: RuleFields[Key],
  ) {
    editor.update(
      field,
      fieldEdit(editor.base, editor.draft?.fields, field, value),
    );
    setCopied(false);
    setCopyFailed(false);
  }

  async function save(resolveConflict = false, retryCreate = false) {
    if (!ready || saving.current || composing.current) return;
    saving.current = true;
    setPending(true);
    let leaving = false;
    confirmedMissing.current = retryCreate;
    try {
      if (resolveConflict) {
        if (!(await editor.conflict.resolve()))
          throw new Error("Conflict could not be resolved");
      } else if (!(await editor.save())) {
        return;
      }
      const remaining = (
        store.list(accountId, scope) as Draft<Edits<RuleFields>>[]
      ).find((draft) => draft.tabId === store.tabId);
      const newId = created.current;
      if (newId && remaining) {
        const fields = { ...remaining.fields };
        if (fields.text && accepted.current.text !== undefined)
          fields.text = { ...fields.text, before: accepted.current.text };
        if (fields.applies_to && accepted.current.applies_to !== undefined)
          fields.applies_to = {
            ...fields.applies_to,
            before: accepted.current.applies_to,
          };
        store.write(
          { ...scope, resourceId: newId },
          0,
          name,
          fields,
          false,
          undefined,
          true,
        );
        store.discard(remaining);
      }
      if (mounted.current && (newId || !remaining)) {
        leaving = true;
        saved(remaining ? newId : undefined);
      }
    } finally {
      confirmedMissing.current = false;
      if (!leaving) saving.current = false;
      if (mounted.current && !leaving) setPending(false);
    }
  }

  function requestClose() {
    setDiscardFailed(false);
    if (draftId || editor.cancel.request()) close();
  }

  return (
    <>
      <Dialog
        title={t("project-settings:ruleTitle")}
        open={!(editor.conflict.open && conflict)}
        onOpenChange={(open) => {
          if (!open) requestClose();
        }}
        busy={pending}
        initialFocus={textInput}
        actions={
          <>
            <QuietAction disabled={pending} onClick={requestClose}>
              {t("patterns:cancel")}
            </QuietAction>
            {unknownCreate ? (
              <QuietAction
                type="button"
                disabled={!ready}
                onClick={() => void save(false, true)}
              >
                {t("project-settings:confirmedMissing")}
              </QuietAction>
            ) : (
              <PrimaryAction
                type="button"
                disabled={!ready}
                onClick={() => form.current?.requestSubmit()}
              >
                {pending
                  ? t("patterns:saving")
                  : t("project-settings:saveRule")}
              </PrimaryAction>
            )}
          </>
        }
      >
        <form
          ref={form}
          className={styles.ruleForm}
          onSubmit={(event) => {
            event.preventDefault();
            if (!unknownCreate) void save();
          }}
          onCompositionStart={() => {
            composing.current = true;
          }}
          onCompositionEnd={() => {
            composing.current = false;
          }}
          onKeyDown={(event) => {
            const composingNow =
              composing.current ||
              event.nativeEvent.isComposing ||
              event.keyCode === 229;
            if (
              composingNow &&
              event.key === "Enter" &&
              !(event.target instanceof HTMLTextAreaElement)
            )
              event.preventDefault();
            if (
              (event.ctrlKey || event.metaKey) &&
              event.key.toLowerCase() === "s" &&
              !composingNow
            ) {
              event.preventDefault();
              if (!event.repeat && !unknownCreate) void save();
            }
          }}
        >
          {!editor.draft && <DraftRecovery {...editor.recovery} />}
          {!editor.stored && (
            <Notice tone="warning">
              {t("project-settings:localDraftFailed")}
            </Notice>
          )}
          <Field
            label={t("project-settings:ruleText")}
            error={errors.text}
            hint={
              Array.from(value.text).length >= 450
                ? t("patterns:characterCount", {
                    length: Array.from(value.text).length,
                    limit: 500,
                  })
                : undefined
            }
            control={(props) => (
              <GrowingTextarea
                {...props}
                name="text"
                variant="compact"
                lang={language}
                value={value.text}
                ref={textInput}
                onChange={(text) => update("text", text)}
              />
            )}
          />
          <Field
            label={t("project-settings:appliesTo")}
            error={errors.applies_to}
            hint={scopeDescriptions[value.applies_to ?? "all"]}
            control={(props) => (
              <select
                {...props}
                name="applies_to"
                value={value.applies_to ?? ""}
                onChange={(event) =>
                  update(
                    "applies_to",
                    checks.find((option) => option === event.target.value) ??
                      null,
                  )
                }
              >
                <option value="">{scopeName(null)}</option>
                {checks.map((check) => (
                  <option
                    key={check}
                    value={check}
                    title={scopeDescriptions[check]}
                  >
                    {scopeName(check)}
                  </option>
                ))}
              </select>
            )}
          />
          {(removed || unknownCreate) && (
            <Notice
              tone="warning"
              action={
                <>
                  {unknownCreate && (
                    <QuietLink
                      to={settingsPath(id)}
                      target="_blank"
                      rel="noopener"
                    >
                      {t("project-settings:checkRuleList")}
                    </QuietLink>
                  )}
                  {value.text && (
                    <QuietAction
                      type="button"
                      onClick={async () => {
                        try {
                          await copyText(value.text);
                          setCopied(true);
                          setCopyFailed(false);
                        } catch {
                          setCopyFailed(true);
                        }
                      }}
                    >
                      {t("project-settings:copyRule")}
                    </QuietAction>
                  )}
                </>
              }
            >
              {removed
                ? t("project-settings:ruleGone")
                : t("project-settings:unknownCreate")}
            </Notice>
          )}
          {copied && <p role="status">{t("project-settings:copiedRule")}</p>}
          {copyFailed && (
            <Notice tone="warning">
              {t("project-settings:copyRuleFailed")}
            </Notice>
          )}
          {!unknownCreate &&
            editor.status.state === "failed" &&
            !removed &&
            !Object.values(errors).some(Boolean) && (
              <Notice tone="warning">{editor.status.reason}</Notice>
            )}
        </form>
      </Dialog>
      <ConfirmDialog
        open={editor.cancel.open}
        onOpenChange={(open) => {
          if (!open) editor.cancel.close();
        }}
        title={t("drafts:discardChangesTitle")}
        cancelLabel={t("drafts:continueEditing")}
        confirmLabel={t("drafts:discardChanges")}
        destructive
        onConfirm={() => {
          if (!editor.cancel.discard()) {
            setDiscardFailed(true);
            return false;
          }
          close();
        }}
      >
        {discardFailed && (
          <Notice tone="warning">{t("drafts:actionFailed")}</Notice>
        )}
      </ConfirmDialog>
      {editor.conflict.open && conflict && (
        <ConflictDialog
          fields={conflictingFields(
            conflict,
            editor.draft?.fields ?? {},
            undefined,
            accepted.current,
          ).map((field) =>
            field === "text"
              ? {
                  label: t("project-settings:ruleText"),
                  mine: value.text,
                  current: conflict.text,
                }
              : {
                  label: t("project-settings:appliesTo"),
                  mine: scopeName(value.applies_to),
                  current: scopeName(conflict.applies_to),
                },
          )}
          onClose={editor.conflict.close}
          keepCurrent={() => {
            if (!editor.discard(conflict))
              throw new Error("Draft could not be discarded");
            close();
          }}
          keepMine={() => save(true)}
        />
      )}
    </>
  );
}
