import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { PrimaryAction, QuietAction, QuietLink } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { getDraftStore } from "../../shared/draft-store";
import type { DraftStore } from "../../shared/draft-store";
import { useDraftedRecord } from "../../shared/useDraftedRecord";
import { isActiveRun } from "../../shared/useRunPoller";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { describeLayoutMark, loadBookReport } from "../book/public";
import { sceneKeys } from "../scenes/keys";
import {
  loadScene,
  loadScenes,
  loadVersion,
  SceneDraft,
  scenePath,
  setScreenplayChoice,
} from "../scenes/public";
import {
  checkAdaptation,
  layoutFields,
  loadAdaptation,
  loadLayout,
  mergeLayout,
  resource,
  scriptKeys,
  writeLayout,
} from "./data";
import type { Adaptation, Layout, Mark, Run, Scene } from "./data";
import { ScriptRuns } from "./ScriptRuns";
import { ScriptExport } from "./ScriptExport";
import styles from "./Script.module.css";

export function Script() {
  const { t } = useTranslation();
  const api = useApi();
  const { id: project } = useProject();
  const [store, setStore] = useState<DraftStore>();
  const [storeError, setStoreError] = useState(false);
  useEffect(() => {
    void getDraftStore().then(setStore, () => setStoreError(true));
  }, []);
  const scenes = useQuery({
    queryKey: scriptKeys.scenes(project),
    queryFn: ({ signal }) => loadScenes(api, project, signal),
  });
  const layout = useQuery({
    queryKey: scriptKeys.layout(project),
    queryFn: ({ signal }) => loadLayout(api, project, signal),
  });
  const failed = [scenes, layout].find((query) => query.error && !query.data);
  return (
    <ProjectPage layout="book">
      {failed?.error ? (
        <ErrorState
          message={failed.error.message}
          retry={() => void failed.refetch()}
        />
      ) : storeError ? (
        <Notice tone="warning">{t("script:draftsUnavailable")}</Notice>
      ) : scenes.data && layout.data && store ? (
        <ScriptWorkspace
          key={project}
          record={layout.data}
          scenes={scenes.data}
          store={store}
        />
      ) : (
        <LoadingState />
      )}
    </ProjectPage>
  );
}

function ScriptWorkspace({
  record,
  scenes,
  store,
}: {
  record: Layout;
  scenes: Scene[];
  store: DraftStore;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const account = useSignedInUser();
  const cache = useQueryClient();
  const [search, navigate] = useSearchParams();
  const reading = scenes
    .filter(({ narrative_pos }) => narrative_pos !== null)
    .sort((a, b) => a.narrative_pos! - b.narrative_pos!);
  const current =
    reading.find(({ id }) => id === search.get("scene")) ?? reading[0];
  const view = search.get("view");
  const mode = view === "compare" || view === "write" ? view : "read";
  const [live, setLive] = useState<Run>();
  const scroll = useRef(new Map<string, number>());
  const adaptation = useQuery({
    queryKey: scriptKeys.adaptation(project.id, current?.id ?? ""),
    enabled: Boolean(current),
    queryFn: ({ signal }) =>
      loadAdaptation(api, project.id, current!.id, signal),
  });
  const report = useQuery({
    queryKey: [...scriptKeys.report(project.id), "docx"],
    queryFn: ({ signal }) =>
      loadBookReport(api, project.id, signal, { format: "docx" }, "screenplay"),
  });
  const editor = useDraftedRecord({
    store,
    record,
    scope: {
      accountId: account.id,
      projectId: project.id,
      resource,
      resourceId: "screenplay",
    },
    fields: layoutFields,
    merge: mergeLayout,
    revision: ({ revision }) => revision,
    title: () => t("script:navigation"),
    automatic: false,
    missingIsDeleted: false,
    load: () => loadLayout(api, project.id),
    write: async (draft, conflict) => {
      const saved = await writeLayout(api, draft, conflict);
      cache.setQueryData(scriptKeys.layout(project.id), saved);
      await cache.invalidateQueries({
        queryKey: scriptKeys.report(project.id),
      });
      return saved;
    },
  });
  const draft = mergeLayout(editor.base, editor.values);
  const marks = new Map(draft.marks.map((mark) => [mark.scene_id, mark]));
  const pending = Boolean(editor.draft);
  const conflict = editor.conflict.current;
  const outcomes = live?.scene_outcomes;
  const runActive = isActiveRun(live);
  useEffect(() => {
    if (!outcomes) return;
    for (const { scene_id } of outcomes) {
      void cache.invalidateQueries({
        queryKey: sceneKeys.versions(project.id, scene_id, "screenplay"),
      });
      void cache.invalidateQueries({
        queryKey: scriptKeys.adaptation(project.id, scene_id),
      });
    }
    void cache.invalidateQueries({ queryKey: scriptKeys.report(project.id) });
    if (
      !runActive ||
      outcomes.some(({ outcome }) => outcome === "unavailable")
    ) {
      void cache.invalidateQueries({ queryKey: scriptKeys.scenes(project.id) });
      void cache.invalidateQueries({
        queryKey: scriptKeys.deletedScenes(project.id),
      });
    }
  }, [cache, project.id, outcomes, runActive]);
  const unavailable = new Set(
    outcomes
      ?.filter(({ outcome }) => outcome === "unavailable")
      .map(({ scene_id }) => scene_id),
  );
  const missing = new Set(report.data?.not_adapted);
  const awaitingChoice = new Set(report.data?.unselected_adaptations);
  const changed = new Set(report.data?.prose_changed);
  const unfinished = new Set(report.data?.unfinished);
  const differs = new Set(report.data?.draft_differs);
  const chosenScenes = new Set(
    reading.filter(({ id }) => !missing.has(id)).map(({ id }) => id),
  );

  function select(id: string, nextMode = mode, draftFrom?: string) {
    const params = new URLSearchParams(search);
    params.set("scene", id);
    params.set("view", nextMode);
    if (draftFrom) params.set("draftFrom", draftFrom);
    else params.delete("draftFrom");
    navigate(params);
  }

  function changeMark(next: Mark) {
    editor.update(
      `mark:${next.scene_id}`,
      next.start || next.left_out ? JSON.stringify(next) : null,
    );
  }

  const settingLabels: Record<string, string> = {
    title: t("script:scriptTitle"),
    author: t("book:settings.author"),
    screenplay_kind: t("script:kind"),
    scene_numbering: t("script:numbering"),
    adaptation_notes: t("script:adaptationNotes"),
    allow_voice_over: t("script:allowVoiceOver"),
    text_encoding: t("book:settings.encoding"),
    missing_text: t("book:settings.missingText"),
  };
  function describeSetting(key: string, layout: Layout) {
    if (key.startsWith("mark:"))
      return describeLayoutMark(
        t,
        layout.marks.find(({ scene_id }) => scene_id === key.slice(5)),
        true,
      );
    const settings = layout.settings;
    if (key === "screenplay_kind")
      return t(`common:codes.ScreenplayKind.${settings.screenplay_kind}`);
    if (key === "scene_numbering")
      return t(`common:codes.SceneNumbering.${settings.scene_numbering}`);
    if (key === "text_encoding")
      return t(`common:codes.TextEncoding.${settings.text_encoding}`);
    if (key === "missing_text")
      return settings.missing_text === "omit"
        ? t("book:settings.omit")
        : t("book:settings.placeholder");
    const value = layoutFields(layout)[key];
    if (typeof value === "boolean")
      return value ? t("book:editor.on") : t("book:editor.off");
    return typeof value === "string" && value ? value : t("book:editor.blank");
  }

  return (
    <article className={styles.workspace}>
      <nav className={styles.order} aria-label={t("script:readingOrder")}>
        <h1>{t("script:navigation")}</h1>
        <ol>
          {reading.map((scene, position) => {
            const mark = marks.get(scene.id);
            return (
              <li key={scene.id}>
                {mark?.start === "chapter" && !mark.left_out && (
                  <p className={styles.episode}>
                    {mark.heading || mark.title || t("script:episodeStart")}
                  </p>
                )}
                <QuietAction
                  className={styles.sceneRow}
                  aria-current={current?.id === scene.id}
                  onClick={() => select(scene.id)}
                >
                  <span>{position + 1}</span>
                  <span lang={project.writing_language}>{scene.title}</span>
                  <span>
                    {mark?.left_out ? (
                      t("script:leftOut")
                    ) : unavailable.has(scene.id) ? (
                      t("script:stateUnavailable")
                    ) : report.data ? (
                      <State
                        awaitingChoice={
                          awaitingChoice.has(scene.id) ||
                          (current?.id === scene.id &&
                            Boolean(adaptation.data?.new_version_id))
                        }
                        adaptation={{
                          status: changed.has(scene.id)
                            ? "prose_changed"
                            : missing.has(scene.id)
                              ? "not_adapted"
                              : "adapted",
                          unfinished: unfinished.has(scene.id),
                          draft_differs: differs.has(scene.id),
                        }}
                      />
                    ) : report.error ? (
                      t("script:stateUnavailable")
                    ) : (
                      t("script:stateLoading")
                    )}
                  </span>
                </QuietAction>
              </li>
            );
          })}
        </ol>
      </nav>
      <div className={styles.main}>
        {current ? (
          <>
            <header className={styles.header}>
              <h2 lang={project.writing_language}>{current.title}</h2>
              <nav className={styles.actions} aria-label={t("script:view")}>
                <QuietAction
                  aria-current={mode === "read"}
                  onClick={() => select(current.id, "read")}
                >
                  {t("script:read")}
                </QuietAction>
                <QuietAction
                  aria-current={mode === "compare"}
                  onClick={() => select(current.id, "compare")}
                >
                  {t("script:compare")}
                </QuietAction>
                <QuietAction
                  aria-current={mode === "write"}
                  onClick={() => select(current.id, "write")}
                >
                  {t("script:write")}
                </QuietAction>
              </nav>
            </header>
            {search.get("scene") && search.get("scene") !== current.id && (
              <Notice>{t("script:sceneUnavailable")}</Notice>
            )}
            <ScriptRuns
              project={project.id}
              current={current}
              rows={reading}
              marks={marks}
              blocked={pending}
              adapted={Boolean(
                adaptation.data?.chosen_version_id ||
                adaptation.data?.new_version_id,
              )}
              chosen={Boolean(adaptation.data?.chosen_version_id)}
              chosenScenes={report.data ? chosenScenes : new Set()}
              onProgress={setLive}
            >
              {adaptation?.error && !adaptation.data ? (
                <ErrorState
                  message={adaptation.error.message}
                  retry={() => void adaptation.refetch()}
                />
              ) : adaptation?.data ? (
                <SelectedScene
                  key={current.id}
                  scene={current}
                  adaptation={adaptation.data}
                  mode={mode}
                  store={store}
                  onWrite={() => select(current.id, "write")}
                  onRead={() => select(current.id, "read")}
                  onCompare={() => select(current.id, "compare")}
                  useAsDraft={(id) => select(current.id, "write", id)}
                  draftFrom={search.get("draftFrom") ?? undefined}
                  onDraftSourceOpened={() => select(current.id, "write")}
                  live={live}
                  scroll={scroll.current}
                />
              ) : (
                <LoadingState />
              )}
            </ScriptRuns>
          </>
        ) : (
          <EmptyState
            title={t("script:noScenes")}
            description={t("script:noScenesHelp")}
          />
        )}
        <ScriptExport
          project={project.id}
          scenes={reading}
          current={current}
          settings={draft.settings}
          mark={current && marks.get(current.id)}
          pending={pending}
          status={editor.status}
          onSave={() => void editor.save()}
          update={editor.update}
          changeMark={changeMark}
          reveal={(id) => select(id, "read")}
        />
        {conflict && conflict !== "deleted" && editor.conflict.open && (
          <ConflictDialog
            variant="settings"
            title={t("book:editor.conflict")}
            note={t("book:editor.conflictHelp")}
            fields={Object.entries(editor.draft?.fields ?? {}).map(([key]) => ({
              label: key.startsWith("mark:")
                ? (reading.find(({ id }) => key === `mark:${id}`)?.title ??
                  t("book:report.deleted"))
                : (settingLabels[key] ?? t("book:editor.layoutSetting")),
              mine: describeSetting(key, draft),
              current: describeSetting(key, conflict),
            }))}
            onClose={editor.conflict.close}
            keepMine={async () => {
              if (!(await editor.conflict.resolve()))
                throw new Error(t("errors:unexpected"));
            }}
            keepCurrent={() => {
              if (!editor.discard(conflict))
                throw new Error(t("errors:unexpected"));
            }}
          />
        )}
      </div>
    </article>
  );
}

function State({
  adaptation,
  awaitingChoice,
}: {
  adaptation: Pick<Adaptation, "status" | "unfinished" | "draft_differs">;
  awaitingChoice: boolean;
}) {
  const { t } = useTranslation();
  return (
    <>
      {awaitingChoice
        ? t("script:awaitingChoice")
        : adaptation.status === "prose_changed"
          ? t("script:proseChanged")
          : adaptation.status === "adapted"
            ? t("script:adapted")
            : t("script:notAdapted")}
      {adaptation.unfinished && <> · {t("script:unfinished")}</>}
      {awaitingChoice && adaptation.status === "prose_changed" && (
        <> · {t("script:proseChanged")}</>
      )}
      {adaptation.draft_differs && <> · {t("script:different")}</>}
    </>
  );
}

function SelectedScene({
  scene,
  adaptation,
  mode,
  store,
  onWrite,
  onRead,
  onCompare,
  useAsDraft,
  draftFrom,
  onDraftSourceOpened,
  live,
  scroll,
}: {
  scene: Scene;
  adaptation: Adaptation;
  mode: "read" | "compare" | "write";
  store: DraftStore;
  onWrite(): void;
  onRead(): void;
  onCompare(): void;
  useAsDraft(id: string): void;
  draftFrom?: string;
  onDraftSourceOpened(): void;
  live?: Run;
  scroll: Map<string, number>;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const cache = useQueryClient();
  const [writeError, setWriteError] = useState<string>();
  const [checking, setChecking] = useState(false);
  const [choosing, setChoosing] = useState<string>();
  const [choiceError, setChoiceError] = useState<string>();
  const checkingRef = useRef(false);
  const detail = useQuery({
    queryKey: scriptKeys.scene(project.id, scene.id),
    enabled: mode !== "read",
    queryFn: ({ signal }) => loadScene(api, project.id, scene.id, signal),
  });
  const proseId = adaptation.prose_version_id;
  const scriptId = adaptation.chosen_version_id;
  const savedId = live?.scene_outcomes?.find(
    ({ scene_id }) => scene_id === scene.id,
  )?.version_id;
  const newId =
    adaptation.new_version_id ?? (savedId && !scriptId ? savedId : undefined);
  const displayId = newId ?? scriptId;
  const prose = useQuery({
    queryKey: scriptKeys.version(project.id, scene.id, proseId ?? ""),
    enabled: Boolean(proseId),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, proseId!, signal),
  });
  const script = useQuery({
    queryKey: scriptKeys.version(
      project.id,
      scene.id,
      displayId ?? "",
      "screenplay",
    ),
    enabled: Boolean(displayId) && mode === "read",
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, displayId!, signal, "screenplay"),
  });
  const chosenScript = useQuery({
    queryKey: scriptKeys.version(
      project.id,
      scene.id,
      scriptId ?? "",
      "screenplay",
    ),
    enabled: Boolean(newId && scriptId) && mode === "read",
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, scriptId!, signal, "screenplay"),
  });
  const sourceId = adaptation.source_version_id;
  const source = useQuery({
    queryKey: scriptKeys.version(project.id, scene.id, sourceId ?? ""),
    enabled: Boolean(sourceId && adaptation.status === "prose_changed"),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, sourceId!, signal),
  });
  function refresh() {
    void cache.invalidateQueries({
      queryKey: scriptKeys.adaptation(project.id, scene.id),
    });
    void cache.invalidateQueries({ queryKey: scriptKeys.report(project.id) });
  }
  async function stillRight() {
    if (checkingRef.current) return;
    checkingRef.current = true;
    setChecking(true);
    setWriteError(undefined);
    try {
      await checkAdaptation(api, project.id, scene.id, adaptation);
    } catch (error) {
      if (error instanceof ApiError) setWriteError(error.message);
    } finally {
      refresh();
      checkingRef.current = false;
      setChecking(false);
    }
  }
  const writingHere =
    live?.writing?.scene_id === scene.id ? live.writing : undefined;
  const runningHere =
    writingHere ||
    live?.scene_outcomes?.some(
      ({ scene_id, outcome }) => scene_id === scene.id && outcome === "running",
    );
  const arriving = runningHere ? (writingHere?.text ?? "") : undefined;
  const currentLabel =
    arriving !== undefined
      ? t("script:writingUnchosen")
      : newId && script.data
        ? t("script:newVersion", { number: script.data.version_number })
        : newId
          ? t("script:awaitingChoice")
          : t("script:screenplay");
  const manuscript = (
    <Reading
      label={t("script:prose")}
      heading={t("script:proseReadOnly")}
      metadata={prose.data && <VersionCredit version={prose.data} />}
      id={`${scene.id}:prose:${proseId}`}
      scroll={scroll}
    >
      {prose.error ? (
        <ErrorState
          message={prose.error.message}
          retry={() => void prose.refetch()}
        />
      ) : proseId && prose.isPending ? (
        <LoadingState />
      ) : prose.data ? (
        <div className={styles.prose} lang={project.writing_language}>
          {prose.data.content.text}
        </div>
      ) : (
        <p>
          {t("script:noProse")}{" "}
          <QuietLink to={`${scenePath(project.id, scene.id)}?view=write`}>
            {t("script:goToWriting")}
          </QuietLink>
        </p>
      )}
    </Reading>
  );
  const workbench = detail.data ? (
    <SceneDraft
      scene={{
        ...detail.data,
        chosen_version_id: scriptId ?? null,
        chosen_unfinished: adaptation.unfinished,
        draft_differs: adaptation.draft_differs,
      }}
      format="screenplay"
      store={store}
      comparing={mode === "compare"}
      onFormatSaved={refresh}
      onWrite={onWrite}
      onPlan={onRead}
      draftFrom={draftFrom}
      onDraftSourceOpened={onDraftSourceOpened}
    />
  ) : detail.error ? (
    <ErrorState
      message={detail.error.message}
      retry={() => void detail.refetch()}
    />
  ) : (
    <LoadingState />
  );
  return (
    <>
      {adaptation.status === "prose_changed" && (
        <div className={styles.changed} role="status">
          <div>
            <strong>{t("script:proseChanged")}</strong>
            <p>
              {source.data &&
                t("script:sourceVersion", {
                  version: source.data.version_number,
                })}
              {source.error instanceof ApiError &&
                source.error.status === 404 &&
                t("script:sourceUnavailable")}
              {prose.data &&
                t("script:currentVersion", {
                  version: prose.data.version_number,
                })}
              {!source.data && !prose.data && t("script:changedHelp")}
            </p>
            {writeError && <p>{writeError}</p>}
          </div>
          <div className={styles.actions}>
            {mode !== "compare" && (
              <QuietAction onClick={onCompare}>
                {t("script:compare")}
              </QuietAction>
            )}
            {proseId && scriptId && (
              <QuietAction
                disabled={checking}
                onClick={() => void stillRight()}
              >
                {t("script:stillRight")}
              </QuietAction>
            )}
          </div>
        </div>
      )}
      {adaptation.checked_explicitly &&
        adaptation.checked_version_id &&
        adaptation.checked_version_id === proseId &&
        adaptation.status === "adapted" && (
          <Notice>{t("script:checked")}</Notice>
        )}
      {mode !== "compare" && <ScreenplayHelp />}
      {choosing && (
        <ConfirmDialog
          open
          title={t("script:chooseNew")}
          description={t("script:chooseVersionHelp")}
          confirmLabel={t("script:chooseNew")}
          onOpenChange={(open) => {
            if (!open) setChoosing(undefined);
          }}
          onConfirm={async () => {
            try {
              const next = await setScreenplayChoice(
                api,
                project.id,
                scene.id,
                { version_id: choosing },
              );
              cache.setQueryData(
                scriptKeys.adaptation(project.id, scene.id),
                next,
              );
              refresh();
              setChoosing(undefined);
            } catch (error) {
              setChoiceError(
                error instanceof ApiError
                  ? error.message
                  : t("errors:unexpected"),
              );
              return false;
            }
          }}
        >
          {choiceError && <Notice tone="warning">{choiceError}</Notice>}
        </ConfirmDialog>
      )}
      {mode === "compare" ? (
        workbench
      ) : (
        <div className={styles.pages}>
          <div>
            {mode === "write" ? (
              <WritingSource>{manuscript}</WritingSource>
            ) : (
              manuscript
            )}
          </div>
          {mode === "write" ? (
            workbench
          ) : (
            <Reading
              label={currentLabel}
              id={`${scene.id}:script:${displayId}`}
              metadata={
                arriving === undefined &&
                script.data && (
                  <VersionCredit version={script.data} showNumber={!newId} />
                )
              }
              actions={
                arriving === undefined &&
                newId &&
                script.data && (
                  <div className={styles.actions}>
                    <PrimaryAction
                      onClick={() => {
                        setChoiceError(undefined);
                        setChoosing(newId);
                      }}
                    >
                      {t("script:chooseNew")}
                    </PrimaryAction>
                    <QuietAction onClick={() => useAsDraft(newId)}>
                      {t("script:useAsDraft")}
                    </QuietAction>
                    {scriptId && (
                      <span className={styles.versionCredit}>
                        {chosenScript.data
                          ? t("script:exportUsesVersion", {
                              number: chosenScript.data.version_number,
                            })
                          : t("script:exportUsesChosen")}
                      </span>
                    )}
                  </div>
                )
              }
              scroll={scroll}
            >
              {arriving !== undefined ? (
                <div
                  className={styles.screenplay}
                  lang={project.writing_language}
                >
                  {arriving}
                </div>
              ) : script.error ? (
                <ErrorState
                  message={script.error.message}
                  retry={() => void script.refetch()}
                />
              ) : displayId && script.isPending ? (
                <LoadingState />
              ) : script.data ? (
                <div
                  lang={project.writing_language}
                  className={styles.screenplay}
                >
                  {(
                    script.data.content.text.match(
                      /[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$/gu,
                    ) ?? []
                  ).map((raw, index) => {
                    const line = script.data.screenplay_lines?.[index];
                    const voice = line?.voice_over;
                    const shown = raw.replace(/[\r\n]+$/u, "");
                    const labelledVoice =
                      /画外音|畫外音|旁白|内心独白|內心獨白|V\.O\.|O\.S\./iu.test(
                        shown,
                      );
                    const asideStart = line?.aside
                      ? raw.indexOf(line.aside)
                      : -1;
                    return (
                      <div
                        key={index}
                        className={styles.line}
                        data-kind={line?.kind}
                        data-voice={voice || undefined}
                        data-group={
                          (index > 0 &&
                            (line?.kind !==
                              script.data?.screenplay_lines?.[index - 1]
                                ?.kind ||
                              line?.kind === "scene")) ||
                          undefined
                        }
                      >
                        {line && raw.trim() && (
                          <span className={styles.visuallyHidden}>
                            {t(
                              `common:codes.ScreenplayLineKind.${line.kind}`,
                            )}{" "}
                          </span>
                        )}
                        {line?.aside && asideStart >= 0 ? (
                          <>
                            {shown.slice(0, asideStart)}
                            <em>{line.aside}</em>
                            {shown.slice(asideStart + line.aside.length)}
                          </>
                        ) : (
                          shown
                        )}
                        {voice && !labelledVoice && (
                          <span className={styles.lineLabel}>
                            {t("script:voiceOver")}
                          </span>
                        )}
                        {line?.doubtful && (
                          <span className={styles.lineLabel}>
                            {t("script:doubtfulLine", { line: index + 1 })}
                          </span>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p>{t("script:noScript")}</p>
              )}
            </Reading>
          )}
        </div>
      )}
    </>
  );
}

function Reading({
  label,
  heading,
  metadata,
  actions,
  id,
  scroll,
  children,
}: {
  label: string;
  heading?: string;
  metadata?: React.ReactNode;
  actions?: React.ReactNode;
  id: string;
  scroll: Map<string, number>;
  children: React.ReactNode;
}) {
  const pane = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (pane.current) pane.current.scrollTop = scroll.get(id) ?? 0;
  }, [id, scroll]);
  return (
    <section className={styles.paper}>
      <h3>{heading ?? label}</h3>
      {metadata && <p className={styles.versionCredit}>{metadata}</p>}
      {actions}
      <div
        className={styles.reading}
        ref={pane}
        tabIndex={0}
        role="region"
        aria-label={label}
        onScroll={(event) => scroll.set(id, event.currentTarget.scrollTop)}
      >
        {children}
      </div>
    </section>
  );
}

function VersionCredit({
  version,
  showNumber = true,
}: {
  version: Pick<
    components["schemas"]["VersionDetail"],
    "version_number" | "origin"
  >;
  showNumber?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <>
      {showNumber && (
        <>{t("scenes:versionNumber", { number: version.version_number })} · </>
      )}
      {t(`common:codes.Origin.${version.origin}`)}
    </>
  );
}

function ScreenplayHelp() {
  const { t } = useTranslation();
  return (
    <details className={styles.scriptHelp}>
      <summary>{t("script:howToWrite")}</summary>
      <p>{t("script:lineHelp")}</p>
      <pre>{t("script:writingExample")}</pre>
    </details>
  );
}

const narrowScript = "(max-width: 940px)";

function subscribeNarrow(change: () => void) {
  const query = window.matchMedia?.(narrowScript);
  query?.addEventListener("change", change);
  return () => query?.removeEventListener("change", change);
}

function isNarrow() {
  return window.matchMedia?.(narrowScript).matches ?? false;
}

function WritingSource({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation();
  const narrow = useSyncExternalStore(subscribeNarrow, isNarrow, () => false);
  return narrow ? (
    <details>
      <summary>{t("script:proseReadOnly")}</summary>
      {children}
    </details>
  ) : (
    children
  );
}
