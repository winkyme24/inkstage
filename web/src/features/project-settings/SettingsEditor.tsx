import { useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { keys } from "../../api/keys";
import { PrimaryAction } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
import type { DraftStore } from "../../shared/draft-store";
import { Notice } from "../../shared/Notice";
import { SavedReceipt, useSavedReceipt } from "../../shared/SavedReceipt";
import { ProjectPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { ProjectFields } from "./ProjectFields";
import {
  DraftFeedback,
  aborted,
  useEditorDraft,
  visibleError,
} from "./editor-draft";
import { settingsKeys } from "./keys";
import {
  equal,
  readChange,
  SettingsConflict,
  settingsResource,
  validProject,
  writeProject,
} from "./settings-data";
import type { ProjectFields as Values } from "./settings-data";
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
  const receipt = useSavedReceipt();
  const editor = useEditorDraft(
    store,
    { accountId, projectId: id, resource: settingsResource, resourceId: id },
    initial,
    name,
    (settled) => {
      if (!saving.current) {
        refresh();
        if (settled) {
          setFailed(undefined);
          setConflict(undefined);
          receipt.saved();
        }
      }
    },
  );
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState<unknown>();
  const [conflict, setConflict] = useState<Values>();
  const [resetVersion, setResetVersion] = useState(0);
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
  const fields = Object.keys(labels) as (keyof Values)[];
  const failure = visibleError(failed);
  const errors = failure
    ? fieldErrors(failure, i18n, [...fields, "rigour.logic", "rigour.setting"])
    : {};
  const message =
    failure?.message ??
    (failed instanceof Error &&
    !(failed instanceof ApiError) &&
    !aborted(failed)
      ? t("drafts:actionFailed")
      : undefined);
  const ready = Boolean(editor.draft && validProject(editor.value) && !pending);

  function refresh() {
    void cache.invalidateQueries({ queryKey: keys.project(id) });
    void cache.invalidateQueries({ queryKey: keys.projects });
    void cache.invalidateQueries({ queryKey: settingsKeys.document(id) });
  }

  async function save(compared?: Values) {
    const draft = editor.draft;
    if (!draft || !ready || composing.current || saving.current) return;
    saving.current = true;
    setPending(true);
    setFailed(undefined);
    try {
      let confirmed = editor.value;
      await store.save(draft, async () => {
        confirmed = await writeProject(api, id, readChange(draft), compared);
      });
      editor.confirm(confirmed);
      setConflict(undefined);
      receipt.saved();
    } catch (error) {
      if (error instanceof SettingsConflict) setConflict(error.latest);
      else if (!compared) setFailed(error);
      if (compared) throw error;
    } finally {
      saving.current = false;
      setPending(false);
      refresh();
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
          <DraftFeedback
            editor={editor}
            busy={pending}
            failureMessage={
              failed ? undefined : t("project-settings:settingsPaused")
            }
          />
          <ProjectFields
            key={resetVersion}
            value={editor.value}
            update={(field, next) => {
              editor.write({ ...editor.value, [field]: next });
              receipt.clear();
              setFailed(undefined);
            }}
            errors={errors}
            disabled={pending}
          />
          {message && !Object.keys(errors).length && (
            <Notice tone="warning">{message}</Notice>
          )}
          <p className={styles.note}>{t("project-settings:simultaneous")}</p>
        </form>
        <div className={styles.ruleColumn}>{rules}</div>
      </div>
      {conflict && (
        <ConflictDialog
          fields={fields
            .filter((field) => !equal(editor.value[field], conflict[field]))
            .map((field) => ({
              label: labels[field],
              mine: compareLabel(editor.value, field),
              current: compareLabel(conflict, field),
            }))}
          onClose={() => setConflict(undefined)}
          keepCurrent={() => {
            if (!editor.discard(conflict))
              throw new Error("Draft could not be discarded");
            setResetVersion((version) => version + 1);
          }}
          keepMine={() => save(conflict)}
        />
      )}
    </ProjectPage>
  );
}
