import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { ReactNode, SyntheticEvent } from "react";
import { flushSync } from "react-dom";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { ConfirmDialog } from "../../shared/Dialog";
import { DraftRecovery } from "../../shared/DraftRecovery";
import { useActionFocus } from "../../shared/useActionFocus";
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
  loadVersion,
  listVersions,
  proseFields,
  proseLimit,
  proseResource,
  replaceProse,
  saveVersion,
  setChoice,
  setScreenplayChoice,
  screenplayResource,
  writeProse,
} from "./draft-data";
import type { ProseDraft, SceneVersion, WritingFormat } from "./draft-data";
import { sceneKeys } from "./keys";
import { scopeFor } from "./scene-data";
import type { Scene } from "./scene-data";
import { ChosenMark, ErasureWarning, VersionHistory } from "./VersionHistory";
import { SceneCompare } from "./SceneCompare";
import { CompareInvolved } from "./CompareInvolved";
import { SceneRuns } from "./SceneRuns";
import type { SceneEdit, SceneEditTool, SceneRun } from "./run-data";
import type { SceneSummary } from "./scene-data";
import styles from "./SceneDraft.module.css";

type Action =
  | { kind: "save" }
  | { kind: "chooseDraft" }
  | { kind: "clear" }
  | {
      kind: "choose" | "replace" | "restoreChosen" | "erase";
      version: SceneVersion;
    };

const nativeProseGrowth =
  typeof CSS !== "undefined" && CSS.supports?.("field-sizing", "content");

type Props = {
  scene: Scene;
  store: DraftStore;
  onPlan: () => void;
  onSceneSaved?: (scene: Scene) => void;
  onFormatSaved?: () => void;
  format?: WritingFormat;
  sceneRefreshNotice?: ReactNode;
  comparing?: boolean;
  onWrite?: () => void;
  onCompare?: () => void;
  readingOrder?: SceneSummary[];
  onCompareScene?: (id: string) => void;
  onReview?: (version: string) => void;
  sceneTabs?: ReactNode;
  draftFrom?: string;
  onDraftSourceOpened?: () => void;
};

export function SceneDraft(props: Props) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const query = useQuery({
    queryKey: sceneKeys.draft(project.id, props.scene.id, props.format),
    queryFn: ({ signal }) =>
      loadProse(
        api,
        project.id,
        props.scene.id,
        signal,
        undefined,
        props.format,
      ),
    structuralSharing: (previous, incoming) =>
      newestProse(previous as ProseDraft | undefined, incoming as ProseDraft),
  });
  if (!query.data && query.error)
    return (
      <ErrorState
        message={query.error.message}
        retry={() => void query.refetch()}
      />
    );
  return query.data ? (
    <DraftEditor
      key={`${props.scene.id}:${props.format ?? "prose"}`}
      {...props}
      record={query.data}
      backgroundNotice={
        query.error && (
          <Notice
            tone="warning"
            action={
              <QuietAction onClick={() => void query.refetch()}>
                {t("common:retry")}
              </QuietAction>
            }
          >
            {t("scenes:draftRefreshFailed", { message: query.error.message })}
          </Notice>
        )
      }
    />
  ) : (
    <LoadingState />
  );
}

function newestProse(previous: ProseDraft | undefined, incoming: ProseDraft) {
  return previous && previous.revision >= incoming.revision
    ? previous
    : incoming;
}

function moveCaretBelowTextToEnd(field: HTMLTextAreaElement, y: number) {
  const end = field.value.length;
  if (
    field.selectionStart === end ||
    field.selectionStart !== field.selectionEnd
  )
    return;
  const paper = field.parentElement;
  if (!paper) return;
  const top = field.getBoundingClientRect().top;
  if (y - top < Number.parseFloat(getComputedStyle(field).lineHeight)) return;

  // Measure only on a click. The native field still sizes itself while typing.
  const measure = document.createElement("div");
  measure.className = `${styles.proseMirror} ${styles.caretMeasure}`;
  measure.setAttribute("aria-hidden", "true");
  measure.textContent = field.value + "\u200b";
  paper.append(measure);
  const belowText = y - top >= measure.getBoundingClientRect().height;
  measure.remove();
  if (belowText) field.setSelectionRange(end, end);
}

function DraftEditor({
  scene,
  store,
  record,
  onPlan,
  onSceneSaved,
  onFormatSaved,
  format,
  backgroundNotice,
  sceneRefreshNotice,
  comparing,
  onWrite,
  onCompare,
  readingOrder,
  onCompareScene,
  onReview,
  sceneTabs,
  draftFrom,
  onDraftSourceOpened,
}: Props & { record: ProseDraft; backgroundNotice: ReactNode }) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const account = useSignedInUser();
  const cache = useQueryClient();
  const titleId = useId();
  const countId = useId();
  const scope = useMemo(
    () =>
      scopeFor(
        account.id,
        project.id,
        format === "screenplay" ? screenplayResource : proseResource,
        scene.id,
      ),
    [account.id, project.id, scene.id, format],
  );
  const [history, setHistory] = useState(false);
  const [historyDialog, setHistoryDialog] = useState(false);
  const [action, setAction] = useState<Action>();
  const [failure, setFailure] = useState<string>();
  const [submitted, setSubmitted] = useState<string>();
  const [cleanedPaste, setCleanedPaste] = useState(false);
  const [mixing, setMixing] = useState(false);
  const [useCursor, setUseCursor] = useState(true);
  const [mixFailure, setMixFailure] = useState<string>();
  const [live, setLive] = useState<SceneRun>();
  const [edit, setEdit] = useState<SceneEdit>();
  const [editOpening, setEditOpening] = useState(false);
  const [editFailure, setEditFailure] = useState<string>();
  const openingEdit = useRef(false);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const actionFocus = useActionFocus();
  const comparePanel = useRef<HTMLElement>(null);
  const cursor = useRef<number | undefined>(undefined);
  const mixParent = useRef<string | undefined>(undefined);
  const taking = useRef(false);
  const resolution = useRef<"mine" | "other" | undefined>(undefined);
  const versionToggle = useRef<HTMLButtonElement>(null);
  const versions = useQuery({
    queryKey: sceneKeys.versions(project.id, scene.id, format),
    queryFn: ({ signal }) =>
      listVersions(api, project.id, scene.id, signal, format),
  });

  function refresh() {
    onFormatSaved?.();
    void cache.invalidateQueries({ queryKey: sceneKeys.list(project.id) });
    void cache.invalidateQueries({
      queryKey: sceneKeys.detail(project.id, scene.id),
    });
    void cache.invalidateQueries({
      queryKey: sceneKeys.versions(project.id, scene.id, format),
    });
  }

  function remember(next: ProseDraft) {
    cache.setQueryData<ProseDraft>(
      sceneKeys.draft(project.id, scene.id, format),
      (previous) => newestProse(previous, next),
    );
    return next;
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
    load: async () =>
      remember(
        await loadProse(
          api,
          project.id,
          scene.id,
          undefined,
          undefined,
          format,
        ),
      ),
    write: async (snapshot) => remember(await writeProse(api, snapshot)),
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
  const seedId =
    editor.base.revision === 0 && !editor.draft
      ? scene.chosen_version_id
      : undefined;
  const seed = useQuery({
    queryKey: sceneKeys.version(project.id, scene.id, seedId ?? "", format),
    enabled: Boolean(seedId),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, seedId!, signal, format),
  });
  const draftTextShown =
    seedId && seed.data ? seed.data.content.text : editor.values.text;
  const draftParents =
    seedId && seed.data ? [seedId] : editor.values.parent_ids;
  const length = Array.from(draftTextShown).length;
  const tooLong = length > proseLimit;
  const chosen = versions.data?.find(
    ({ id }) => id === scene.chosen_version_id,
  );
  const canChooseDraft =
    !tooLong &&
    length > 0 &&
    !seedId &&
    (!scene.chosen_version_id || Boolean(chosen));
  const chosenNumber =
    chosen &&
    t("scenes:versionNumber", {
      number: chosen.version_number,
    });
  const parents = draftParents.map((id) =>
    seedId === id && seed.data
      ? seed.data
      : versions.data?.find((version) => version.id === id),
  );
  const draftOrigin = parents.some((parent) => !parent)
    ? t("scenes:draftOriginUnknown")
    : parents.some((parent) => parent?.origin !== "author")
      ? parents.length === 1
        ? t("common:codes.Origin.edited")
        : t("common:codes.Origin.mixed")
      : t("common:codes.Origin.author");

  useEffect(() => {
    if (format !== "screenplay" || !draftFrom || !versions.data) return;
    const version = versions.data.find(({ id }) => id === draftFrom);
    setSubmitted(undefined);
    setFailure(version ? undefined : t("script:versionUnavailable"));
    if (version) setAction({ kind: "replace", version });
    onDraftSourceOpened?.();
  }, [draftFrom, format, onDraftSourceOpened, t, versions.data]);

  function open(next: Action) {
    setSubmitted(undefined);
    setFailure(undefined);
    setAction(next);
  }

  function rememberCursor(event: SyntheticEvent<HTMLTextAreaElement>) {
    cursor.current = event.currentTarget.selectionEnd;
  }

  async function startDraftEdit(tool: SceneEditTool) {
    if (openingEdit.current) return;
    openingEdit.current = true;
    setEditOpening(true);
    setEditFailure(undefined);
    try {
      const confirmed = await editor.flushDraft();
      if (confirmed.status !== "confirmed") {
        setEditFailure(t("scenes:saveBeforeActing"));
        if (confirmed.reason === "conflict") void editor.save();
        return;
      }
      const latest = newestProse(
        confirmed.record,
        await loadProse(api, project.id, scene.id),
      );
      remember(latest);
      if (!latest.text.trim()) return;
      setEdit({
        tool,
        title: t("scenes:workingDraft"),
        text: latest.text,
        reference: { draft_revision: latest.revision },
      });
    } catch (error) {
      setEditFailure(
        error instanceof ApiError ? error.message : t("drafts:actionFailed"),
      );
    } finally {
      openingEdit.current = false;
      setEditOpening(false);
    }
  }

  async function takeParagraph(version: SceneVersion, paragraph: string) {
    if (taking.current) return false;
    taking.current = true;
    setMixFailure(undefined);
    try {
      const confirmed = await editor.flushDraft();
      if (confirmed.status !== "confirmed") {
        setMixFailure(t("scenes:saveBeforeActing"));
        if (confirmed.reason === "conflict") void editor.save();
        return false;
      }
      if (seedId && !seed.data && confirmed.record.revision === 0) return false;
      const text =
        confirmed.record.revision === 0 && seedId && seed.data
          ? seed.data.content.text
          : confirmed.record.text;
      const position = useCursor
        ? Math.min(cursor.current ?? text.length, text.length)
        : text.length;
      const before = text.slice(0, position);
      const after = text.slice(position);
      const prefix =
        before && !before.endsWith("\n\n")
          ? before.endsWith("\n")
            ? "\n"
            : "\n\n"
          : "";
      const suffix =
        after && !after.startsWith("\n\n")
          ? after.startsWith("\n")
            ? "\n"
            : "\n\n"
          : "";
      const insertion = prefix + paragraph + suffix;
      if (Array.from(text).length + Array.from(insertion).length > proseLimit) {
        setMixFailure(t("scenes:proseTooLong"));
        return false;
      }
      flushSync(() => setMixing(true));
      if (!mixing) comparePanel.current?.scrollTo({ top: 0 });
      if (!textarea.current || textarea.current.value !== text) {
        setMixFailure(t("scenes:saveBeforeActing"));
        return false;
      }
      textarea.current.focus({ preventScroll: true });
      textarea.current.setSelectionRange(position, position);
      mixParent.current = version.id;
      // Native insertion keeps the change in the same undo stack as typing.
      if (!document.execCommand("insertText", false, insertion)) {
        setMixFailure(t("scenes:runInsertFailed"));
        return false;
      }
      cursor.current = position + insertion.length;
      return true;
    } finally {
      mixParent.current = undefined;
      taking.current = false;
    }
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
          await saveVersion(
            api,
            project.id,
            scene.id,
            {
              draft_revision: revision,
            },
            format,
          );
          setSubmitted(t("scenes:versionSaved"));
          break;
        case "chooseDraft":
        case "choose":
        case "clear": {
          const choice =
            action.kind === "chooseDraft"
              ? { draft_revision: revision }
              : action.kind === "choose"
                ? { version_id: action.version.id }
                : undefined;
          if (format === "screenplay")
            await setScreenplayChoice(api, project.id, scene.id, choice);
          else
            onSceneSaved?.(await setChoice(api, project.id, scene.id, choice));
          if (action.kind === "clear")
            actionFocus.afterDialog(
              () => textarea.current ?? document.getElementById(titleId),
            );
          break;
        }
        case "replace":
        case "restoreChosen": {
          const next = await replaceProse(
            api,
            project.id,
            scene.id,
            {
              revision,
              version_id: action.version.id,
            },
            format,
          );
          remember(next);
          setHistory(false);
          actionFocus.afterDialog(
            () => textarea.current ?? document.getElementById(titleId),
          );
          if (comparing) onWrite?.();
          break;
        }
        case "erase":
          await eraseVersion(
            api,
            project.id,
            scene.id,
            action.version.id,
            format,
          );
          actionFocus.afterDialog(() => versionToggle.current);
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
          return remember(
            await replaceProse(
              api,
              project.id,
              scene.id,
              {
                ...fields,
                revision: other.revision,
                resolve_conflict: true,
              },
              format,
            ),
          );
        await saveVersion(
          api,
          project.id,
          scene.id,
          {
            draft_revision: other.revision,
            ...fields,
          },
          format,
        );
        return remember(other);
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
    chooseDraft: [
      t("scenes:chooseDraft"),
      format === "screenplay"
        ? t("script:chooseDraftHelp")
        : t("scenes:chooseDraftHelp"),
    ],
    choose: [
      t("scenes:chooseVersion"),
      format === "screenplay"
        ? t("script:chooseVersionHelp")
        : t("scenes:chooseVersionHelp"),
    ],
    clear: [
      t("scenes:clearChoice"),
      format === "screenplay"
        ? t("script:clearChoiceHelp")
        : t("scenes:clearChoiceHelp"),
    ],
    replace: [
      format === "screenplay"
        ? t("script:useAsDraft")
        : t("scenes:replaceDraft"),
      t("scenes:replaceDraftHelp"),
    ],
    restoreChosen: [
      format === "screenplay"
        ? t("script:restoreChosen")
        : t("scenes:restoreChosen"),
      t("scenes:replaceDraftHelp"),
    ],
    erase: [
      t("scenes:eraseVersionTitle", {
        number: action?.kind === "erase" ? action.version.version_number : 0,
      }),
      t("scenes:eraseVersionHelp"),
    ],
  };
  const titleOnPaper = format === "screenplay" && !comparing && !history;
  return (
    <section
      className={styles.workspace}
      aria-labelledby={titleId}
      data-prose-focus=""
      data-format={format}
      data-comparing={comparing || undefined}
      data-mixing={mixing || undefined}
    >
      <div
        className={styles.sceneHeader}
        data-screenplay={format === "screenplay" || undefined}
      >
        <QuietAction onClick={onPlan}>
          {format === "screenplay" ? t("script:read") : t("scenes:backToPlan")}
        </QuietAction>
        {!titleOnPaper && (
          <h1
            id={titleId}
            tabIndex={-1}
            lang={
              format !== "screenplay" ? project.writing_language : undefined
            }
          >
            {format === "screenplay" ? t("script:compareHeading") : scene.title}
          </h1>
        )}
        {sceneTabs}
        {scene.chosen_version_id && (
          <ChosenMark>
            {chosenNumber
              ? t("scenes:chosenNumber", { version: chosenNumber })
              : t("scenes:chosen")}
          </ChosenMark>
        )}
        {scene.chosen_unfinished && <span>{t("scenes:unfinished")}</span>}
        {comparing && (
          <QuietAction onClick={onWrite}>
            {format === "screenplay"
              ? t("script:write")
              : t("scenes:editDraft")}
          </QuietAction>
        )}
        <QuietAction
          ref={versionToggle}
          aria-pressed={history}
          onClick={() => setHistory((open) => !open)}
        >
          {history
            ? comparing
              ? t("scenes:runCompare")
              : t("scenes:editDraft")
            : t("scenes:history")}
        </QuietAction>
      </div>
      {submitted && <Notice tone="success">{submitted}</Notice>}
      {sceneRefreshNotice}
      {backgroundNotice}
      {!editor.draft && <DraftRecovery {...editor.recovery} />}
      {!editor.stored && (
        <Notice tone="warning">{t("scenes:storageFailure")}</Notice>
      )}
      {other === "deleted" && (
        <Notice tone="warning">{t("scenes:deletedWhileWriting")}</Notice>
      )}
      {(comparing || mixing) && !history && (
        <section
          ref={comparePanel}
          className={mixing ? styles.mixPanel : styles.comparePanel}
          aria-label={t("scenes:runCompare")}
        >
          {comparing && !mixing && readingOrder && (
            <nav
              className={styles.compareReadingOrder}
              aria-label={t("scenes:readingOrder")}
            >
              <h2>{t("scenes:readingOrder")}</h2>
              <ul>
                {readingOrder.map((entry) => (
                  <li key={entry.id} lang={project.writing_language}>
                    <QuietAction
                      aria-current={entry.id === scene.id}
                      onClick={() => onCompareScene?.(entry.id)}
                    >
                      {entry.title}
                    </QuietAction>
                  </li>
                ))}
              </ul>
            </nav>
          )}
          <div className={styles.compareContent}>
            {comparing && format !== "screenplay" && (
              <div
                hidden={mixing}
                className={styles.runShelf}
                data-empty={(!versions.data?.length && !live) || undefined}
              >
                <SceneRuns
                  scene={scene}
                  compare
                  edit={edit}
                  onEditClose={() => setEdit(undefined)}
                  onWriting={setLive}
                  hasVersions={Boolean(versions.data?.length)}
                />
              </div>
            )}
            {versions.error && (
              <ErrorState
                heading="h3"
                message={versions.error.message}
                retry={() => void versions.refetch()}
              />
            )}
            {!versions.data && versions.isPending && <LoadingState />}
            {mixing && (
              <div className={styles.historyActions}>
                <label>
                  {t("scenes:runInsertAt")}{" "}
                  <select
                    className={styles.takeTarget}
                    value={useCursor ? "cursor" : "end"}
                    onChange={(event) =>
                      setUseCursor(event.currentTarget.value === "cursor")
                    }
                  >
                    <option value="cursor">{t("scenes:runCursor")}</option>
                    <option value="end">{t("scenes:runEnd")}</option>
                  </select>
                </label>
                <QuietAction
                  onClick={() => {
                    setMixing(false);
                    if (!comparing)
                      requestAnimationFrame(() => textarea.current?.focus());
                  }}
                >
                  {t("scenes:runCloseMix")}
                </QuietAction>
              </div>
            )}
            {mixFailure && <Notice tone="warning">{mixFailure}</Notice>}
            {versions.data && (
              <SceneCompare
                key={versions.data.find(({ run_id }) => run_id)?.id}
                scene={scene}
                format={format}
                versions={versions.data}
                mixing={mixing}
                live={mixing ? undefined : live}
                startEdit={
                  mixing || live || format === "screenplay"
                    ? undefined
                    : setEdit
                }
                destination={
                  useCursor && cursor.current !== undefined
                    ? t("scenes:runCursor")
                    : t("scenes:runEnd")
                }
                choose={(version) => open({ kind: "choose", version })}
                review={format !== "screenplay" ? onReview : undefined}
                replace={(version) => open({ kind: "replace", version })}
                clear={() => open({ kind: "clear" })}
                take={takeParagraph}
              />
            )}
          </div>
          {comparing && !mixing && format !== "screenplay" && (
            <CompareInvolved scene={scene} />
          )}
        </section>
      )}
      {!comparing && !mixing && mixFailure && (
        <Notice tone="warning">{mixFailure}</Notice>
      )}
      {!comparing && editFailure && (
        <Notice tone="warning">{editFailure}</Notice>
      )}
      {!comparing && format !== "screenplay" && (
        <SceneRuns
          scene={scene}
          edit={edit}
          editOnly
          onEditClose={() => setEdit(undefined)}
          onEditAccepted={onCompare}
          onEditRefresh={
            edit ? () => void startDraftEdit(edit.tool) : undefined
          }
          editRefreshing={editOpening}
        />
      )}
      {history ? (
        <VersionHistory
          scene={scene}
          format={format}
          store={store}
          onDialog={setHistoryDialog}
          choose={(version) => open({ kind: "choose", version })}
          replace={(version) => open({ kind: "replace", version })}
          erase={(version) => open({ kind: "erase", version })}
          clear={() => open({ kind: "clear" })}
        />
      ) : (
        <EditorFrame
          headingClassName={styles.editorBar}
          bodyClassName={styles.editorBody}
          headingLeading={
            <div className={styles.draftOrigin}>
              <span>{draftOrigin}</span>
              {seedId && seed.data ? (
                <span>
                  {t("scenes:draftStartsFromChosen", {
                    number: seed.data.version_number,
                  })}
                </span>
              ) : (
                !seedId &&
                editor.status.state === "idle" && (
                  <span role="status">{t("patterns:saved")}</span>
                )
              )}
            </div>
          }
          status={editor.status}
          onSave={() => void editor.save()}
          secondarySave
          actions={
            <>
              {!mixing && format !== "screenplay" && (
                <>
                  <QuietAction
                    disabled={
                      tooLong || !length || editOpening || Boolean(seedId)
                    }
                    onClick={() => void startDraftEdit("scene_revise")}
                  >
                    {t("scenes:reviseText")}
                  </QuietAction>
                  <QuietAction
                    disabled={
                      tooLong || !length || editOpening || Boolean(seedId)
                    }
                    onClick={() => void startDraftEdit("scene_continue")}
                  >
                    {t("scenes:continueText")}
                  </QuietAction>
                </>
              )}
              {!mixing && (
                <QuietAction
                  onClick={() => {
                    setMixFailure(undefined);
                    setMixing((open) => !open);
                  }}
                >
                  {t("scenes:runMix")}
                </QuietAction>
              )}
              <QuietAction
                disabled={tooLong || !length || Boolean(seedId)}
                onClick={() => open({ kind: "save" })}
              >
                {t("scenes:saveVersion")}
              </QuietAction>
              {!scene.draft_differs && (
                <PrimaryAction
                  disabled={!canChooseDraft}
                  onClick={() => open({ kind: "chooseDraft" })}
                >
                  {t("scenes:chooseDraft")}
                </PrimaryAction>
              )}
            </>
          }
        >
          {scene.draft_differs && (
            <div className={styles.difference}>
              <p>
                {chosenNumber
                  ? format === "screenplay"
                    ? t("script:exportsVersion", { version: chosenNumber })
                    : t("scenes:exportsVersion", { version: chosenNumber })
                  : format === "screenplay"
                    ? t("script:draftDiffers")
                    : t("scenes:draftDiffersHelp")}
              </p>
              <div className={styles.historyActions}>
                <QuietAction
                  disabled={!chosen || tooLong}
                  onClick={() => {
                    if (chosen)
                      open({ kind: "restoreChosen", version: chosen });
                  }}
                >
                  {format === "screenplay"
                    ? t("script:restoreChosen")
                    : t("scenes:restoreChosen")}
                </QuietAction>
                <PrimaryAction
                  disabled={!canChooseDraft}
                  onClick={() => open({ kind: "chooseDraft" })}
                >
                  {t("scenes:chooseDraft")}
                </PrimaryAction>
              </div>
            </div>
          )}
          <div className={styles.paperScroll}>
            <div className={styles.paper} {...editor.fieldEvents}>
              <div className={styles.paperHeading}>
                <label
                  id={titleOnPaper ? titleId : undefined}
                  htmlFor={countId + "-draft"}
                >
                  {format === "screenplay"
                    ? t("script:workingDraftHeading", { origin: draftOrigin })
                    : t("scenes:workingDraft")}
                </label>
                <span id={countId}>
                  {t("patterns:characterCount", { length, limit: proseLimit })}
                </span>
              </div>
              {tooLong && (
                <Notice tone="warning">{t("scenes:proseTooLong")}</Notice>
              )}
              {seedId &&
                !seed.data &&
                (seed.error ? (
                  <ErrorState
                    message={seed.error.message}
                    retry={() => void seed.refetch()}
                  />
                ) : (
                  <LoadingState />
                ))}
              {cleanedPaste && (
                <Notice tone="warning">
                  {t("scenes:proseControlsCleaned")}
                </Notice>
              )}
              <div className={styles.proseGrowth}>
                <textarea
                  ref={textarea}
                  data-scene-draft={scene.id}
                  id={countId + "-draft"}
                  className={styles.manuscript}
                  lang={project.writing_language}
                  rows={1}
                  aria-describedby={countId}
                  aria-invalid={tooLong || undefined}
                  value={draftTextShown}
                  disabled={Boolean(seedId && !seed.data)}
                  onSelect={rememberCursor}
                  onInput={rememberCursor}
                  onCompositionEnd={rememberCursor}
                  onClick={(event) => {
                    if (event.detail === 1 && !event.shiftKey)
                      moveCaretBelowTextToEnd(
                        event.currentTarget,
                        event.clientY,
                      );
                    rememberCursor(event);
                  }}
                  onPaste={(event) => {
                    const input = event.clipboardData.getData("text/plain");
                    // Match the controls rejected by UserText. Preserve pasted line breaks.
                    const text = input.replace(
                      /[\x00-\x08\x0B\x0C\x0E-\x1F]/gu,
                      (char) => (char === "\v" || char === "\f" ? "\n" : ""),
                    );
                    if (text === input) return;
                    event.preventDefault();
                    // Native insertion keeps the cleaned paste in the undo history.
                    if (text) document.execCommand("insertText", false, text);
                    setCleanedPaste(true);
                  }}
                  onChange={(event) => {
                    editor.stage({
                      text: event.currentTarget.value,
                      parent_ids: mixParent.current
                        ? [...new Set([...draftParents, mixParent.current])]
                        : draftParents,
                    });
                  }}
                />
                {!nativeProseGrowth && (
                  <div aria-hidden="true" className={styles.proseMirror}>
                    {draftTextShown}
                    {"\u00a0"}
                  </div>
                )}
              </div>
            </div>
          </div>
        </EditorFrame>
      )}
      {action && (
        <ConfirmDialog
          open
          title={actionText[action.kind][0]!}
          description={actionText[action.kind][1]!}
          confirmLabel={
            action.kind === "erase"
              ? t("scenes:permanentErase")
              : actionText[action.kind][0]!
          }
          destructive={action.kind === "erase"}
          restoreFocus={actionFocus.restoreFocus}
          onOpenChange={(open) => {
            if (!open) setAction(undefined);
          }}
          onConfirm={confirm}
        >
          {(action.kind === "chooseDraft" || action.kind === "choose") && (
            <p>
              {t("scenes:choiceExport", {
                title: scene.title,
                source:
                  action.kind === "chooseDraft"
                    ? t("scenes:workingDraft")
                    : t("scenes:versionNumber", {
                        number: action.version.version_number,
                      }),
                origin:
                  action.kind === "chooseDraft"
                    ? draftOrigin
                    : t(`common:codes.Origin.${action.version.origin}`),
                length: t("scenes:chosenLength", {
                  count:
                    action.kind === "chooseDraft"
                      ? length
                      : action.version.char_count,
                }),
              })}
            </p>
          )}
          {action.kind === "chooseDraft" &&
            chosen &&
            length * 2 < chosen.char_count && (
              <Notice tone="warning">
                {t("scenes:shorterDraft", {
                  current: chosen.char_count,
                  draft: length,
                })}
              </Notice>
            )}
          {action.kind === "erase" && (
            <ErasureWarning screenplay={format === "screenplay"} />
          )}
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
