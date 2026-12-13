import { PrimaryAction, QuietAction, QuietLink } from "../../shared/Actions";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { DraftRecovery } from "../../shared/DraftRecovery";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import { DraftDialog } from "../../shared/Dialog";
import type { Draft, DraftStore } from "../../shared/draft-store";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { visibleError } from "./editor-draft";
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
}: {
  ruleId: string;
  initial: RuleFields;
  missing?: boolean;
  store: DraftStore;
  close: () => void;
  refresh: () => void;
  saved: (pendingRule?: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, name, writing_language: language } = useProject();
  const { id: accountId } = useSignedInUser();
  const [pending, setPending] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [copied, setCopied] = useState(false);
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
      resourceId: ruleId,
    }),
    [accountId, id, ruleId],
  );
  const editor = useDraftedRecord<Edits<RuleFields>, RuleFields>({
    store,
    scope,
    record: initial,
    fields: track,
    revision: withoutRevision,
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
      return confirmed;
    },
    describeError(error, draft) {
      if (
        ruleId === newRuleId &&
        (draft.retryRequired || failureMayHaveCommitted(error))
      )
        return t("project-settings:unknownCreate");
      return visibleError(error)?.message;
    },
    errorFields(error) {
      const failure = visibleError(error);
      return failure ? fieldErrors(failure, i18n, ["text", "applies_to"]) : {};
    },
    reviewUnknown: async () => (ruleId === newRuleId ? undefined : "retry"),
    onSaved: refresh,
  });
  const value = applyEdits(editor.base, editor.values);
  const removed = missing || editor.conflict === "deleted";
  const conflict = editor.conflict === "deleted" ? undefined : editor.conflict;
  const unknownCreate =
    ruleId === newRuleId && Boolean(editor.draft?.retryRequired);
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

  async function save(compared?: RuleFields) {
    if (!ready || saving.current || composing.current) return;
    saving.current = true;
    setPending(true);
    let leaving = false;
    try {
      if (!(await editor.save(true, compared))) return;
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
      if (!leaving) saving.current = false;
      if (mounted.current && !leaving) setPending(false);
    }
  }

  return (
    <>
      <DraftDialog
        title={t("project-settings:ruleTitle")}
        open={!conflict}
        onOpenChange={(open) => {
          if (!open) close();
        }}
        busy={pending}
        dirty={Boolean(editor.draft)}
        discard={() => editor.discard()}
        initialFocus={textInput}
        actions={
          unknownCreate ? (
            <QuietAction
              type="button"
              disabled={!ready}
              onClick={() => void save(editor.base).catch(() => undefined)}
            >
              {t("project-settings:confirmedMissing")}
            </QuietAction>
          ) : (
            <PrimaryAction
              type="button"
              disabled={!ready}
              onClick={() => form.current?.requestSubmit()}
            >
              {pending ? t("patterns:saving") : t("project-settings:saveRule")}
            </PrimaryAction>
          )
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
          {!editor.draft && (
            <DraftRecovery
              candidates={editor.candidates}
              currentTab={store.tabId}
              owner={editor.owner}
              openDraft={editor.openDraft}
              discardSource={editor.discardSource}
            />
          )}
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
          {removed && (
            <Notice
              tone="warning"
              action={
                value.text && (
                  <QuietAction
                    type="button"
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(value.text);
                        setCopied(true);
                        setCopyFailed(false);
                      } catch {
                        setCopyFailed(true);
                      }
                    }}
                  >
                    {t("project-settings:copyRule")}
                  </QuietAction>
                )
              }
            >
              {t("project-settings:ruleGone")}
            </Notice>
          )}
          {copied && <p role="status">{t("project-settings:copiedRule")}</p>}
          {copyFailed && (
            <Notice tone="warning">
              {t("project-settings:copyRuleFailed")}
            </Notice>
          )}
          {unknownCreate ? (
            <Notice
              tone="warning"
              action={
                <QuietLink to={settingsPath(id)} target="_blank" rel="noopener">
                  {t("project-settings:checkRuleList")}
                </QuietLink>
              }
            >
              {t("project-settings:unknownCreate")}
            </Notice>
          ) : (
            editor.status.state === "failed" &&
            !removed &&
            !Object.values(errors).some(Boolean) && (
              <Notice tone="warning">{editor.status.reason}</Notice>
            )
          )}
        </form>
      </DraftDialog>
      {conflict && (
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
          onClose={() => editor.setConflict(undefined)}
          keepCurrent={() => {
            if (!editor.discard(conflict))
              throw new Error("Draft could not be discarded");
            close();
          }}
          keepMine={() => save(conflict)}
        />
      )}
    </>
  );
}

function failureMayHaveCommitted(error: unknown) {
  return (
    error instanceof ApiError &&
    (error.code === "network" || error.code === "unexpected")
  );
}
