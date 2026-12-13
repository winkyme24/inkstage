import { cacheConfirmedRecord } from "../../shared/record-cache";
import { useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { fieldErrors } from "../../api/errors";
import { keys } from "../../api/keys";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
import type { DraftStore } from "../../shared/draft-store";
import { ConfirmDraftDiscard, DraftRecovery } from "../../shared/DraftRecovery";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import { Notice } from "../../shared/Notice";
import { SavedReceipt, useSavedReceipt } from "../../shared/SavedReceipt";
import { ProjectPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { ProjectFields } from "./ProjectFields";
import { visibleError } from "./editor-draft";
import { settingsKeys } from "./keys";
import {
  acceptedFields,
  applyEdits,
  conflictingFields,
  fieldEdit,
  hasText,
  latestProject,
  settingsDocument,
  settingsResource,
  tagsOf,
  track,
  withoutRevision,
  writeProject,
} from "./settings-data";
import type { Edits, ProjectFields as Values } from "./settings-data";
import styles from "./Settings.module.css";

export function SettingsEditor({
  initial,
  store,
  rules,
}: {
  initial: Values;
  store: DraftStore;
  rules: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const { id, name } = useProject();
  const { id: accountId } = useSignedInUser();
  const api = useApi();
  const cache = useQueryClient();
  const form = useId();
  const composing = useRef(false);
  const saving = useRef(false);
  const [pending, setPending] = useState(false);
  const [resetVersion, setResetVersion] = useState(0);
  const receipt = useSavedReceipt();
  const accepted = useRef<Partial<Values>>({});
  const scope = useMemo(
    () => ({
      accountId,
      projectId: id,
      resource: settingsResource,
      resourceId: id,
    }),
    [accountId, id],
  );
  const editor = useDraftedRecord<Edits<Values>, Values>({
    store,
    scope,
    record: initial,
    fields: track,
    revision: withoutRevision,
    versioned: false,
    title: () => name,
    merge: applyEdits,
    automatic: false,
    load: () => latestProject(api, id),
    async write(draft, compared) {
      const confirmed = await writeProject(
        api,
        id,
        draft.fields,
        compared,
        accepted.current,
      );
      accepted.current = {
        ...accepted.current,
        ...acceptedFields(draft.fields, confirmed),
      };
      cacheConfirmedRecord(
        cache,
        settingsKeys.document(id),
        settingsDocument(confirmed),
      );
      cacheConfirmedRecord<ReturnType<typeof useProject>>(
        cache,
        keys.project(id),
        (project) =>
          project && {
            ...project,
            name: confirmed.name,
            writing_language: confirmed.writing_language,
          },
      );
      return confirmed;
    },
    errorFields(error) {
      const failure = visibleError(error);
      return failure
        ? fieldErrors(failure, i18n, [
            ...Object.keys(initial),
            "rigour.logic",
            "rigour.setting",
          ])
        : {};
    },
    reviewUnknown: async () => "retry",
    onSaved: refresh,
  });
  const value = applyEdits(editor.base, editor.values);
  const conflict =
    editor.conflict.current === "deleted" ? undefined : editor.conflict.current;
  const labels = {
    name: t("project-settings:name"),
    writing_language: t("project-settings:language"),
    theme: t("project-settings:theme"),
    genres: t("project-settings:genres"),
    genre_other: t("project-settings:otherGenre"),
    tags: t("project-settings:tags"),
    target_forms: t("project-settings:targets"),
    logic: t("project-settings:logic"),
    setting: t("project-settings:setting"),
  };
  const validation: Record<string, string> = {};
  if (!hasText(value.name, 200))
    validation.name = t("project-settings:invalidName");
  if (!hasText(value.writing_language, 255))
    validation.writing_language = t("project-settings:invalidLanguage");
  if (Array.from(value.theme).length > 4000)
    validation.theme = t("project-settings:invalidTheme");
  if (value.genres.includes("other") && !hasText(value.genre_other, 100))
    validation.genre_other = t("project-settings:invalidOtherGenre");
  if (
    tagsOf(value.tags).length > 20 ||
    tagsOf(value.tags).some((tag) => !hasText(tag, 50))
  )
    validation.tags = t("project-settings:invalidTags");
  const errors = { ...editor.errors, ...validation };
  const ready = Boolean(
    editor.draft && !Object.keys(validation).length && !pending,
  );

  function refresh() {
    void cache.invalidateQueries({ queryKey: keys.project(id), exact: true });
    void cache.invalidateQueries({ queryKey: keys.projects });
    void cache.invalidateQueries({ queryKey: settingsKeys.document(id) });
    receipt.saved();
  }

  async function save(resolveConflict = false) {
    if ((!ready && !resolveConflict) || composing.current || saving.current)
      return;
    saving.current = true;
    setPending(true);
    try {
      if (resolveConflict) {
        if (!(await editor.conflict.resolve()))
          throw new Error("Conflict could not be resolved");
      } else {
        await editor.save();
      }
    } finally {
      saving.current = false;
      setPending(false);
    }
  }

  function compareLabel(values: Values, field: keyof Values) {
    if (field === "genres")
      return values.genres
        .map((code) => t(`common:codes.Genre.${code}`))
        .join(t("project-settings:separator"));
    if (field === "target_forms")
      return values.target_forms
        .map((code) => t(`common:codes.TargetForm.${code}`))
        .join(t("project-settings:separator"));
    if (field === "logic" || field === "setting")
      return t(`common:codes.Rigour.${values[field]}`);
    return values[field];
  }

  return (
    <ProjectPage
      layout="centered"
      fill
      title={t("project-settings:title")}
      actions={
        <>
          {pending || editor.draft ? (
            <span className={styles.receipt} role="status">
              {pending ? t("patterns:saving") : t("patterns:unsaved")}
            </span>
          ) : (
            <SavedReceipt revision={receipt.revision} />
          )}
          {editor.draft && (
            <QuietAction onClick={editor.cancel.request} disabled={pending}>
              {t("project-settings:discard")}
            </QuietAction>
          )}
          <PrimaryAction type="submit" form={form} disabled={!ready}>
            {t("project-settings:saveSettings")}
          </PrimaryAction>
        </>
      }
    >
      <div className={styles.columns}>
        <form
          id={form}
          className={styles.projectForm}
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
            ) {
              event.preventDefault();
            }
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
          {!editor.draft && <DraftRecovery {...editor.recovery} />}
          {!editor.stored && (
            <Notice tone="warning">
              {t("project-settings:localDraftFailed")}
            </Notice>
          )}
          <ProjectFields
            key={resetVersion}
            value={value}
            update={(field, next) => {
              editor.update(
                field,
                fieldEdit(editor.base, editor.draft?.fields, field, next),
              );
              receipt.clear();
            }}
            errors={errors}
          />
          {editor.status.state === "failed" &&
            !Object.values(errors).some(Boolean) && (
              <Notice tone="warning">{editor.status.reason}</Notice>
            )}
          <p className={styles.note}>{t("project-settings:simultaneous")}</p>
        </form>
        <div className={styles.ruleColumn}>{rules}</div>
      </div>
      <ConfirmDraftDiscard
        open={editor.cancel.open}
        onOpenChange={(open) => {
          if (!open) editor.cancel.close();
        }}
        onDiscard={() => {
          if (!editor.cancel.discard()) return false;
          setResetVersion((version) => version + 1);
          receipt.clear();
        }}
      />
      {editor.conflict.open && conflict && (
        <ConflictDialog
          fields={conflictingFields(
            conflict,
            editor.draft?.fields ?? {},
            undefined,
            accepted.current,
          ).map((field) => ({
            label: labels[field],
            mine: compareLabel(value, field),
            current: compareLabel(conflict, field),
          }))}
          onClose={editor.conflict.close}
          keepCurrent={() => {
            if (!editor.discard(conflict))
              throw new Error("Draft could not be discarded");
            setResetVersion((version) => version + 1);
          }}
          keepMine={() => save(true)}
        />
      )}
    </ProjectPage>
  );
}
