import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { DraftDialog } from "../../shared/Dialog";
import type { DraftStore } from "../../shared/draft-store";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import {
  aborted,
  DraftFeedback,
  useEditorDraft,
  visibleError,
} from "./editor-draft";
import {
  checks,
  hasText,
  newRuleId,
  readChange,
  RuleConflict,
  ruleResource,
  writeRule,
} from "./settings-data";
import type { RuleFields } from "./settings-data";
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
  saved: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, name, writing_language: language } = useProject();
  const { id: accountId } = useSignedInUser();
  const saving = useRef(false);
  const editor = useEditorDraft(
    store,
    { accountId, projectId: id, resource: ruleResource, resourceId: ruleId },
    initial,
    name,
    (settled) => {
      if (!saving.current) {
        refresh();
        if (settled) setFailed(undefined);
      }
    },
  );
  const form = useRef<HTMLFormElement>(null);
  const composing = useRef(false);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState<unknown>();
  const [conflict, setConflict] = useState<RuleFields>();
  const [removed, setRemoved] = useState(missing);
  const [unknownCreate, setUnknownCreate] = useState(
    ruleId === newRuleId && Boolean(editor.draft?.retryRequired),
  );
  const value = editor.value;
  const ready =
    !removed &&
    !unknownCreate &&
    !pending &&
    Boolean(editor.draft) &&
    hasText(value.text, 500);
  const failure = visibleError(failed);
  const errors = failure
    ? fieldErrors(failure, i18n, ["text", "applies_to"])
    : {};
  const message =
    failure?.message ??
    (failed instanceof Error &&
    !(failed instanceof ApiError) &&
    !aborted(failed)
      ? t("drafts:actionFailed")
      : undefined);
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
  function update(next: RuleFields) {
    editor.write(next);
    setFailed(undefined);
  }
  async function save(compared?: RuleFields) {
    const draft = editor.draft;
    if (!draft || !ready || saving.current || composing.current) return;
    saving.current = true;
    setPending(true);
    setFailed(undefined);
    try {
      await store.save(draft, () =>
        writeRule(api, id, ruleId, readChange(draft), compared),
      );
      editor.confirm(value);
      saved();
    } catch (error) {
      if (error instanceof RuleConflict) {
        if (error.latest) setConflict(error.latest);
        else {
          setConflict(undefined);
          setRemoved(true);
        }
      } else if (!compared) {
        setFailed(error);
      }
      if (ruleId === newRuleId && failureMayHaveCommitted(error))
        setUnknownCreate(true);
      if (compared) throw error;
    } finally {
      saving.current = false;
      setPending(false);
      refresh();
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
        discard={() => editor.discard(initial)}
        actions={
          unknownCreate ? (
            <QuietAction
              type="button"
              onClick={() => {
                setUnknownCreate(false);
                setFailed(undefined);
              }}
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
            void save();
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
              if (!event.repeat) void save();
            }
          }}
        >
          <DraftFeedback
            editor={editor}
            busy={pending}
            failureMessage={
              failed || unknownCreate
                ? undefined
                : t("project-settings:rulePaused")
            }
          />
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
                readOnly={pending}
                onChange={(text) => update({ ...value, text })}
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
                disabled={pending}
                value={value.applies_to ?? ""}
                onChange={(event) =>
                  update({
                    ...value,
                    applies_to:
                      checks.find((option) => option === event.target.value) ??
                      null,
                  })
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
            <Notice tone="warning">{t("project-settings:ruleGone")}</Notice>
          )}
          {message && !Object.keys(errors).length && (
            <Notice tone="warning">{message}</Notice>
          )}
          {unknownCreate && (
            <p className={styles.note}>{t("project-settings:unknownCreate")}</p>
          )}
        </form>
      </DraftDialog>
      {conflict && (
        <ConflictDialog
          fields={[
            {
              label: t("project-settings:ruleText"),
              mine: value.text,
              current: conflict.text,
            },
            {
              label: t("project-settings:appliesTo"),
              mine: scopeName(value.applies_to),
              current: scopeName(conflict.applies_to),
            },
          ]}
          onClose={() => setConflict(undefined)}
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
