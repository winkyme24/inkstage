import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { ConfirmDialog } from "../../shared/Dialog";
import { DraftRecovery } from "../../shared/DraftRecovery";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { EditorFrame } from "../../shared/ScreenLayout";
import type { DraftStore } from "../../shared/draft-store";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import {
  draftText,
  eraseVersion,
  loadProse,
  proseFields,
  proseLimit,
  proseResource,
  replaceProse,
  saveVersion,
  setChoice,
  writeProse,
} from "./draft-data";
import type { ProseDraft, SceneVersion } from "./draft-data";
import { sceneKeys } from "./keys";
import { scopeFor } from "./scene-data";
import type { Scene } from "./scene-data";
import { VersionHistory } from "./VersionHistory";
import styles from "./SceneDraft.module.css";

type Action =
  | { kind: "save" | "chooseDraft" | "clear" }
  | { kind: "choose" | "replace" | "erase"; version: SceneVersion };

type Props = {
  scene: Scene;
  store: DraftStore;
  onPlan: () => void;
  onSceneSaved: (scene: Scene) => void;
};

export function SceneDraft(props: Props) {
  const api = useApi();
  const project = useProject();
  const query = useQuery({
    queryKey: sceneKeys.draft(project.id, props.scene.id),
    queryFn: ({ signal }) => loadProse(api, project.id, props.scene.id, signal),
  });
  if (query.error)
    return (
      <ErrorState
        message={query.error.message}
        retry={() => void query.refetch()}
      />
    );
  return query.data ? (
    <DraftEditor key={props.scene.id} {...props} record={query.data} />
  ) : (
    <LoadingState />
  );
}

function DraftEditor({
  scene,
  store,
  record,
  onPlan,
  onSceneSaved,
}: Props & { record: ProseDraft }) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const account = useSignedInUser();
  const cache = useQueryClient();
  const titleId = useId();
  const countId = useId();
  const scope = useMemo(
    () => scopeFor(account.id, project.id, proseResource, scene.id),
    [account.id, project.id, scene.id],
  );
  const [history, setHistory] = useState(false);
  const [historyDialog, setHistoryDialog] = useState(false);
  const [readVersion, setReadVersion] = useState<string>();
  const [action, setAction] = useState<Action>();
  const [failure, setFailure] = useState<string>();
  const [submitted, setSubmitted] = useState<string>();
  const resolution = useRef<"mine" | "other" | undefined>(undefined);

  function refresh() {
    void cache.invalidateQueries({ queryKey: sceneKeys.list(project.id) });
    void cache.invalidateQueries({
      queryKey: sceneKeys.detail(project.id, scene.id),
    });
    void cache.invalidateQueries({
      queryKey: sceneKeys.versions(project.id, scene.id),
    });
  }

  const editor = useDraftedRecord({
    store,
    scope,
    record,
    fields: proseFields,
    revision: (draft) => draft.revision,
    title: () => scene.title,
    merge: (previous, fields, revision) => ({
      ...previous,
      ...fields,
      revision: revision ?? previous.revision,
    }),
    load: () => loadProse(api, project.id, scene.id),
    write: (snapshot) => writeProse(api, snapshot),
    onSaved: refresh,
    automatic: true,
    versioned: true,
    suspended: action || historyDialog ? true : undefined,
    describeError: (error) =>
      error instanceof ApiError && error.code === "scene_prose_too_long"
        ? t("scenes:proseTooLong")
        : undefined,
    reviewUnknown: async (snapshot, latest) => {
      if (!resolution.current) return undefined;
      const local = draftText(snapshot);
      if (
        resolution.current === "mine" &&
        latest.revision > snapshot.revision &&
        latest.text === local.text &&
        local.parent_ids.every((parent) => latest.parent_ids?.includes(parent))
      )
        return "confirmed";
      // A repeated archive reuses the identical complete version.
      return "retry";
    },
  });
  const length = Array.from(editor.values.text).length;
  const tooLong = length > proseLimit;

  function open(next: Action) {
    setSubmitted(undefined);
    setFailure(undefined);
    setAction(next);
  }

  async function confirm() {
    if (!action) return false;
    setFailure(undefined);
    try {
      const confirmed = await editor.flushDraft();
      if (confirmed.status !== "confirmed") {
        if (confirmed.reason === "conflict") {
          setAction(undefined);
          void editor.save();
        } else {
          setFailure(
            tooLong ? t("scenes:proseTooLong") : t("scenes:saveBeforeActing"),
          );
        }
        return false;
      }
      const revision = confirmed.record.revision;
      switch (action.kind) {
        case "save":
          await saveVersion(api, project.id, scene.id, {
            draft_revision: revision,
          });
          setSubmitted(t("scenes:versionSaved"));
          break;
        case "chooseDraft":
          onSceneSaved(
            await setChoice(api, project.id, scene.id, {
              draft_revision: revision,
            }),
          );
          break;
        case "choose":
          onSceneSaved(
            await setChoice(api, project.id, scene.id, {
              version_id: action.version.id,
            }),
          );
          break;
        case "clear":
          onSceneSaved(await setChoice(api, project.id, scene.id));
          break;
        case "replace": {
          const next = await replaceProse(api, project.id, scene.id, {
            revision,
            version_id: action.version.id,
          });
          cache.setQueryData(sceneKeys.draft(project.id, scene.id), next);
          setHistory(false);
          break;
        }
        case "erase":
          await eraseVersion(api, project.id, scene.id, action.version.id);
          break;
      }
      refresh();
      setAction(undefined);
    } catch (error) {
      setFailure(
        error instanceof ApiError ? error.message : t("drafts:actionFailed"),
      );
      return false;
    }
  }

  const other = editor.conflict.current;
  async function archive(keep: "mine" | "other") {
    if (!other || other === "deleted")
      throw new ApiError(
        0,
        "missing_scene_draft",
        t("scenes:saveBeforeActing"),
      );
    resolution.current = keep;
    try {
      const ok = await editor.conflict.resolve(async (snapshot) => {
        const fields = draftText(snapshot);
        if (keep === "mine")
          return replaceProse(api, project.id, scene.id, {
            ...fields,
            revision: other.revision,
            resolve_conflict: true,
          });
        await saveVersion(api, project.id, scene.id, {
          draft_revision: other.revision,
          ...fields,
        });
        return other;
      });
      if (!ok)
        throw new ApiError(
          0,
          "scene_draft_archive_failed",
          t("scenes:archiveFailed"),
        );
      refresh();
    } finally {
      resolution.current = undefined;
    }
  }

  const actionText = {
    save: [t("scenes:saveVersion"), t("scenes:saveVersionHelp")],
    chooseDraft: [t("scenes:chooseDraft"), t("scenes:chooseDraftHelp")],
    choose: [t("scenes:chooseVersion"), t("scenes:chooseVersionHelp")],
    clear: [t("scenes:clearChoice"), t("scenes:clearChoiceHelp")],
    replace: [t("scenes:replaceDraft"), t("scenes:replaceDraftHelp")],
    erase: [t("scenes:eraseVersion"), t("scenes:eraseVersionHelp")],
  };
  return (
    <section
      className={styles.workspace}
      aria-labelledby={titleId}
      data-prose-focus=""
    >
      <div className={styles.sceneHeader}>
        <QuietAction onClick={onPlan}>{t("scenes:backToPlan")}</QuietAction>
        <h1 id={titleId} lang={project.writing_language}>
          {scene.title}
        </h1>
        {scene.chosen_version_id && <span>{t("scenes:chosen")}</span>}
        {scene.chosen_unfinished && <span>{t("scenes:unfinished")}</span>}
        <QuietAction
          aria-pressed={history}
          onClick={() => setHistory((open) => !open)}
        >
          {history ? t("scenes:editDraft") : t("scenes:history")}
        </QuietAction>
      </div>
      {scene.draft_differs && (
        <Notice
          action={
            scene.chosen_version_id ? (
              <QuietAction
                onClick={() => {
                  setReadVersion(scene.chosen_version_id ?? undefined);
                  setHistory(true);
                }}
              >
                {t("scenes:readChosen")}
              </QuietAction>
            ) : undefined
          }
        >
          {t("scenes:draftDiffersHelp")}
        </Notice>
      )}
      {submitted && <Notice tone="success">{submitted}</Notice>}
      <DraftRecovery
        {...editor.recovery}
        candidates={editor.recovery.candidates.filter(
          (entry) => entry.version !== editor.draft?.version,
        )}
      />
      {!editor.stored && (
        <Notice tone="warning">{t("scenes:storageFailure")}</Notice>
      )}
      {other === "deleted" && (
        <Notice tone="warning">{t("scenes:deletedWhileWriting")}</Notice>
      )}
      {history ? (
        <VersionHistory
          key={readVersion ?? "history"}
          scene={scene}
          store={store}
          initialVersion={readVersion}
          onDialog={(open) => {
            setHistoryDialog(open);
            if (!open) setReadVersion(undefined);
          }}
          choose={(version) => open({ kind: "choose", version })}
          replace={(version) => open({ kind: "replace", version })}
          erase={(version) => open({ kind: "erase", version })}
          clear={() => open({ kind: "clear" })}
        />
      ) : (
        <EditorFrame
          headingClassName={styles.editorBar}
          status={editor.status}
          onSave={() => void editor.save()}
          actions={
            <>
              <QuietAction
                disabled={tooLong || !length}
                onClick={() => open({ kind: "save" })}
              >
                {t("scenes:saveVersion")}
              </QuietAction>
              <PrimaryAction
                disabled={tooLong || !length}
                onClick={() => open({ kind: "chooseDraft" })}
              >
                {t("scenes:chooseDraft")}
              </PrimaryAction>
            </>
          }
        >
          <div className={styles.paper} {...editor.fieldEvents}>
            <div className={styles.paperHeading}>
              <label htmlFor={countId + "-draft"}>
                {t("scenes:workingDraft")}
              </label>
              <span id={countId}>
                {t("patterns:characterCount", { length, limit: proseLimit })}
              </span>
            </div>
            {tooLong && (
              <Notice tone="warning">{t("scenes:proseTooLong")}</Notice>
            )}
            <textarea
              id={countId + "-draft"}
              className={styles.manuscript}
              lang={project.writing_language}
              rows={12}
              aria-describedby={countId}
              aria-invalid={tooLong || undefined}
              value={editor.values.text}
              onChange={(event) =>
                editor.stage({
                  text: event.currentTarget.value,
                  parent_ids: editor.values.parent_ids,
                })
              }
            />
          </div>
        </EditorFrame>
      )}
      {action && (
        <ConfirmDialog
          open
          title={actionText[action.kind][0]!}
          description={actionText[action.kind][1]!}
          confirmLabel={actionText[action.kind][0]!}
          destructive={action.kind === "erase"}
          onOpenChange={(open) => {
            if (!open) setAction(undefined);
          }}
          onConfirm={confirm}
        >
          {failure && <Notice tone="warning">{failure}</Notice>}
        </ConfirmDialog>
      )}
      {editor.conflict.open && other && other !== "deleted" && !action && (
        <ConflictDialog
          title={t("scenes:proseConflict", { title: scene.title })}
          fields={[
            {
              label: t("scenes:workingDraft"),
              mine: editor.values.text,
              current: other.text,
            },
          ]}
          lang={project.writing_language}
          archived={{
            description: t("scenes:archiveOther"),
            later: t("scenes:decideLater"),
            mine: t("scenes:thisWindowDraft"),
            other: t("scenes:otherWindowDraft"),
            keepMine: t("scenes:useThisWindow"),
            keepOther: t("scenes:useOtherWindow"),
          }}
          onClose={editor.conflict.close}
          keepMine={() => archive("mine")}
          keepCurrent={() => archive("other")}
        />
      )}
    </section>
  );
}
