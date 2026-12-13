import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { ApiError } from "../../api/errors";
import { QuietAction, QuietLink } from "../../shared/Actions";
import { ConflictDialog } from "../../shared/ConflictDialog";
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
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { loadBookReport } from "../book/public";
import { sceneKeys } from "../scenes/keys";
import {
  loadScene,
  loadScenes,
  loadVersion,
  SceneDraft,
  scenePath,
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
  }, [cache, project.id, outcomes]);
  const missing = new Set(report.data?.not_adapted);
  const changed = new Set(report.data?.prose_changed);
  const unfinished = new Set(report.data?.unfinished);
  const differs = new Set(report.data?.draft_differs);

  function select(id: string, nextMode = mode) {
    const params = new URLSearchParams(search);
    params.set("scene", id);
    params.set("view", nextMode);
    navigate(params);
  }

  function changeMark(next: Mark) {
    editor.update(
      `mark:${next.scene_id}`,
      next.start || next.left_out ? JSON.stringify(next) : null,
    );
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
                    ) : report.data ? (
                      <State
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
                live={live}
                scroll={scroll.current}
              />
            ) : (
              <LoadingState />
            )}
            <ScriptRuns
              project={project.id}
              current={current}
              rows={reading}
              marks={marks}
              blocked={pending}
              adapted={Boolean(adaptation.data?.chosen_version_id)}
              onProgress={setLive}
            />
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
            fields={Object.entries(editor.draft?.fields ?? {}).map(
              ([key, mine]) => ({
                label:
                  reading.find(({ id }) => key === `mark:${id}`)?.title ??
                  t("book:editor.layoutSetting"),
                mine: String(mine ?? ""),
                current: String(layoutFields(conflict)[key] ?? ""),
              }),
            )}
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
}: {
  adaptation: Pick<Adaptation, "status" | "unfinished" | "draft_differs">;
}) {
  const { t } = useTranslation();
  return (
    <>
      {adaptation.status === "prose_changed"
        ? t("script:proseChanged")
        : adaptation.status === "adapted"
          ? t("script:adapted")
          : t("script:notAdapted")}
      {adaptation.unfinished && <> · {t("script:unfinished")}</>}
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
  live,
  scroll,
}: {
  scene: Scene;
  adaptation: Adaptation;
  mode: "read" | "compare" | "write";
  store: DraftStore;
  onWrite(): void;
  onRead(): void;
  live?: Run;
  scroll: Map<string, number>;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const cache = useQueryClient();
  const [writeError, setWriteError] = useState<string>();
  const [checking, setChecking] = useState(false);
  const checkingRef = useRef(false);
  const detail = useQuery({
    queryKey: scriptKeys.scene(project.id, scene.id),
    enabled: mode !== "read",
    queryFn: ({ signal }) => loadScene(api, project.id, scene.id, signal),
  });
  const proseId = adaptation.prose_version_id;
  const scriptId = adaptation.chosen_version_id;
  const prose = useQuery({
    queryKey: scriptKeys.version(project.id, scene.id, proseId ?? ""),
    enabled: Boolean(proseId) && mode !== "compare",
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, proseId!, signal),
  });
  const script = useQuery({
    queryKey: scriptKeys.version(
      project.id,
      scene.id,
      scriptId ?? "",
      "screenplay",
    ),
    enabled: Boolean(scriptId) && mode === "read",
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
  const arriving =
    live?.writing?.scene_id === scene.id ? live.writing.text : undefined;
  const manuscript = (
    <Reading
      label={t("script:prose")}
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
        <Notice
          tone="warning"
          action={
            proseId &&
            scriptId && (
              <QuietAction
                disabled={checking}
                onClick={() => void stillRight()}
              >
                {t("script:stillRight")}
              </QuietAction>
            )
          }
        >
          <p>{t("script:changedHelp")}</p>
          {source.data && (
            <p>
              {t("script:sourceVersion", {
                version: source.data.version_number,
              })}
            </p>
          )}
          {source.error instanceof ApiError && source.error.status === 404 && (
            <p>{t("script:sourceUnavailable")}</p>
          )}
          {prose.data && (
            <p>
              {t("script:currentVersion", {
                version: prose.data.version_number,
              })}
            </p>
          )}
          {writeError && <p>{writeError}</p>}
        </Notice>
      )}
      {adaptation.checked_version_id &&
        adaptation.checked_version_id === proseId &&
        adaptation.status === "adapted" && (
          <Notice>{t("script:checked")}</Notice>
        )}
      {mode === "compare" ? (
        workbench
      ) : (
        <div className={styles.pages}>
          {manuscript}
          {mode === "write" ? (
            workbench
          ) : (
            <Reading
              label={t("script:screenplay")}
              id={`${scene.id}:script:${scriptId}`}
              scroll={scroll}
            >
              {arriving !== undefined ? (
                <div className={styles.prose} lang={project.writing_language}>
                  {arriving || t("script:waitingText")}
                </div>
              ) : script.error ? (
                <ErrorState
                  message={script.error.message}
                  retry={() => void script.refetch()}
                />
              ) : scriptId && script.isPending ? (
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
                    const asideStart = line?.aside
                      ? raw.indexOf(line.aside)
                      : -1;
                    return (
                      <div
                        key={index}
                        className={styles.line}
                        data-kind={line?.kind}
                        data-voice={voice || undefined}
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
                            {raw.slice(0, asideStart)}
                            <em>{line.aside}</em>
                            {raw.slice(asideStart + line.aside.length)}
                          </>
                        ) : (
                          raw
                        )}
                        {voice && (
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
  id,
  scroll,
  children,
}: {
  label: string;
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
      <h3>{label}</h3>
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
