import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ApiError } from "../../api/errors";
import { ManuscriptImport } from "../manuscript-import/public";
import { ActionMenu } from "../../shared/ActionMenu";
import { PrimaryAction, QuietAction, QuietLink } from "../../shared/Actions";
import { DataTable, SelectionList } from "../../shared/Collection";
import { ConfirmDialog } from "../../shared/Dialog";
import { useActionFocus } from "../../shared/useActionFocus";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { getDraftStore } from "../../shared/draft-store";
import type { DraftStore } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { bookKeys, GroupingNotice } from "../book/public";
import type { GroupingChange } from "../book/public";
import { outlineKeys } from "../outline/keys";
import { deleteScene, restoreScene } from "./draft-data";
import { RecentlyDeletedScenes } from "./RecentlyDeletedScenes";
import { SceneExport } from "./SceneExport";
import { SceneNameDialog } from "./SceneNameDialog";
import { ScenePlan } from "./ScenePlan";
import { SceneDraft } from "./SceneDraft";
import { SceneReview } from "./SceneReview";
import { sceneKeys } from "./keys";
import {
  loadOutline,
  changeSceneRevision,
  loadScene,
  loadScenes,
  moveScene,
  scenePath,
} from "./scene-data";
import type { Placement, Scene, SceneSummary } from "./scene-data";
import styles from "./Scenes.module.css";

export function Scenes() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const project = useProject();
  const account = useSignedInUser();
  const navigate = useNavigate();
  const cache = useQueryClient();
  const { scene: routeScene } = useParams();
  const [search] = useSearchParams();
  const reviewRuns = useRef(new Map<string, string>());
  const [reviewChoices, setReviewChoices] = useState<Record<string, string>>(
    {},
  );
  const comparing = search.get("view") === "compare";
  const reviewing = search.get("view") === "review";
  const writing = comparing || search.get("view") === "write";
  const wide = writing || (reviewing && search.has("run"));
  const tabs = [
    ["plan", t("review:tabs.plan")],
    ["compare", t("review:tabs.compare")],
    ["write", t("review:tabs.write")],
    ["review", t("review:tabs.review")],
  ] as const;
  const [mode, setMode] = useState<"plan" | "order" | "deleted">(
    search.get("view") === "deleted" ? "deleted" : "plan",
  );
  const [importing, setImporting] = useState(false);
  const [dialog, setDialog] = useState<"create" | SceneSummary>();
  const [store, setStore] = useState<DraftStore>();
  const [movement, setMovement] = useState<string>();
  const [failure, setFailure] = useState<ApiError>();
  const [orderSaved, setOrderSaved] = useState(false);
  const [grouping, setGrouping] = useState<GroupingChange[]>([]);
  const [readingOrderOpen, setReadingOrderOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [deleting, setDeleting] = useState<SceneSummary>();
  const [deleteError, setDeleteError] = useState<string>();
  const [justDeleted, setJustDeleted] = useState<SceneSummary>();
  const [undoBusy, setUndoBusy] = useState(false);
  const [undoError, setUndoError] = useState<string>();
  const readingOrder = useRef<HTMLElement>(null);
  const actionFocus = useActionFocus();
  const restoreImportFocus = useRef(false);
  useEffect(() => {
    void getDraftStore().then(setStore);
  }, []);

  const list = useQuery({
    queryKey: sceneKeys.list(project.id),
    queryFn: ({ signal }) => loadScenes(api, project.id, signal),
  });
  const scenes = list.data ?? [];
  const selected = routeScene ?? scenes[0]?.id;
  const reviewRun = search.get("run");
  useEffect(() => {
    if (!reviewing || !selected) return;
    if (reviewRun) reviewRuns.current.set(selected, reviewRun);
    else reviewRuns.current.delete(selected);
  }, [reviewing, selected, reviewRun]);
  const detail = useQuery({
    queryKey: sceneKeys.detail(project.id, selected ?? ""),
    enabled: Boolean(selected) && mode === "plan",
    queryFn: ({ signal }) => loadScene(api, project.id, selected!, signal),
  });
  const outline = useQuery({
    queryKey: sceneKeys.outline(project.id),
    enabled: Boolean(selected || dialog),
    queryFn: ({ signal }) => loadOutline(api, project.id, signal),
  });
  const placed = scenes.filter(({ narrative_pos }) => narrative_pos !== null);
  const unplaced = scenes.filter(({ narrative_pos }) => narrative_pos === null);

  useLayoutEffect(() => {
    const list = readingOrder.current;
    const current = list?.querySelector<HTMLButtonElement>(
      '[aria-current="true"]',
    );
    if (!list || !current) return;
    const row = current.closest("li") ?? current;
    const container = list.getBoundingClientRect();
    const position = row.getBoundingClientRect();
    if (position.top < container.top)
      list.scrollTop += position.top - container.top;
    else if (position.bottom > container.bottom)
      list.scrollTop += position.bottom - container.bottom;
  }, [selected, readingOrderOpen, list.data, writing]);

  function show(id: string) {
    setMode("plan");
    setReadingOrderOpen(false);
    void navigate(scenePath(project.id, id));
  }

  function selectScene(id: string) {
    if (!reviewing) {
      show(id);
      return;
    }
    setMode("plan");
    setReadingOrderOpen(false);
    void navigate(reviewPath(id));
  }

  function reviewPath(id: string) {
    const run =
      reviewing && selected === id ? reviewRun : reviewRuns.current.get(id);
    return (
      scenePath(project.id, id) +
      `?view=review${run ? `&run=${encodeURIComponent(run)}` : ""}`
    );
  }

  function openDraft(id: string) {
    actionFocus.request(() =>
      document.querySelector<HTMLElement>(`[data-scene-draft="${id}"]`),
    );
    void navigate(scenePath(project.id, id) + "?view=write");
  }

  function focusPlan(id: string) {
    actionFocus.request(() =>
      document.querySelector<HTMLElement>(`[data-scene-plan-title="${id}"]`),
    );
  }

  function update(scene: Scene, refreshList = true) {
    const key = sceneKeys.detail(project.id, scene.id);
    // A detail read started before the save can still contain the previous revision.
    void cache.cancelQueries({ queryKey: key, exact: true });
    cache.setQueryData(key, scene);
    if (refreshList)
      void cache.invalidateQueries({ queryKey: sceneKeys.list(project.id) });
  }

  function refreshStructure() {
    void cache.invalidateQueries({ queryKey: bookKeys.all(project.id) });
    void cache.invalidateQueries({ queryKey: sceneKeys.deleted(project.id) });
    void cache.invalidateQueries({ queryKey: outlineKeys.all(project.id) });
    return cache.invalidateQueries({ queryKey: sceneKeys.list(project.id) });
  }

  async function restored(scene: Scene) {
    const key = sceneKeys.list(project.id);
    void cache.cancelQueries({ queryKey: key, exact: true });
    cache.setQueryData<SceneSummary[]>(key, (current = []) =>
      [...current.filter(({ id }) => id !== scene.id), scene].sort(
        (left, right) =>
          (left.narrative_pos ?? Infinity) -
            (right.narrative_pos ?? Infinity) ||
          left.id.localeCompare(right.id),
      ),
    );
    setJustDeleted(undefined);
    update(scene, false);
    focusPlan(scene.id);
    show(scene.id);
    await refreshStructure();
    setGrouping(scene.layout_changes ?? []);
  }

  async function undoDelete() {
    if (!justDeleted || undoBusy) return;
    setUndoBusy(true);
    setUndoError(undefined);
    try {
      await restored(await restoreScene(api, project.id, justDeleted));
    } catch (error) {
      setUndoError(
        error instanceof ApiError ? error.message : t("drafts:actionFailed"),
      );
    } finally {
      setUndoBusy(false);
    }
  }

  async function remove() {
    if (!deleting) return false;
    setDeleteError(undefined);
    try {
      setGrouping(await deleteScene(api, project.id, deleting));
      const position = scenes.findIndex(({ id }) => id === deleting.id);
      const next = scenes[position + 1] ?? scenes[position - 1];
      cache.setQueryData<SceneSummary[]>(
        sceneKeys.list(project.id),
        (previous) => previous?.filter((scene) => scene.id !== deleting.id),
      );
      cache.removeQueries({
        queryKey: sceneKeys.detail(project.id, deleting.id),
      });
      setJustDeleted({ ...deleting, revision: deleting.revision + 1 });
      actionFocus.afterDialog(() =>
        document.querySelector<HTMLElement>("[data-restore-deleted-scene]"),
      );
      setUndoError(undefined);
      setDeleting(undefined);
      void refreshStructure();
      if (next) show(next.id);
      else void navigate(scenePath(project.id));
    } catch (error) {
      setDeleteError(
        error instanceof ApiError ? error.message : t("drafts:actionFailed"),
      );
      void refreshStructure();
      return false;
    }
  }

  async function move(scene: SceneSummary, placement: Placement) {
    if (!store || movement) return;
    const trigger = document.activeElement;
    const focusAction =
      trigger instanceof HTMLButtonElement &&
      trigger
        .closest("[data-order-scene]")
        ?.getAttribute("data-order-scene") === scene.id
        ? trigger.dataset.orderAction
        : undefined;
    setMovement(scene.id);
    setOrderSaved(false);
    setFailure(undefined);
    try {
      const moved = await changeSceneRevision(
        store,
        account.id,
        project.id,
        scene.id,
        scene.revision,
        () => moveScene(api, project.id, scene, placement),
      );
      update(moved, false);
      setGrouping(moved.layout_changes ?? []);
      void cache.invalidateQueries({ queryKey: bookKeys.all(project.id) });
      await cache.invalidateQueries({ queryKey: sceneKeys.list(project.id) });
      setOrderSaved(true);
    } catch (error) {
      if (
        error instanceof ApiError &&
        ![
          "auth.authentication_required",
          "auth.password_change_required",
          "auth.origin_not_allowed",
        ].includes(error.code)
      ) {
        setFailure(error);
        await cache.invalidateQueries({ queryKey: sceneKeys.list(project.id) });
        await cache.invalidateQueries({
          queryKey: sceneKeys.detail(project.id, scene.id),
        });
      }
    } finally {
      setMovement(undefined);
      if (focusAction)
        requestAnimationFrame(() => {
          if (
            document.activeElement !== document.body &&
            document.activeElement !== trigger
          )
            return;
          const actions = document.getElementById(`scene-order-${scene.id}`);
          (
            actions?.querySelector<HTMLButtonElement>(
              `[data-order-action="${focusAction}"]:enabled`,
            ) ?? actions?.querySelector<HTMLButtonElement>("button:enabled")
          )?.focus();
        });
    }
  }

  function status(scene: SceneSummary) {
    return (
      <span className={styles.rowStatus}>
        <span className={styles.statusLabel}>
          <svg aria-hidden="true" viewBox="0 0 24 24">
            {scene.chosen_version_id ? (
              <path d="M5 3h14v18l-7-4-7 4zM8 10l2.5 2.5L16 7" />
            ) : scene.status === "draft" ? (
              <path d="m3 21 5-1 12-12-4-4L4 16zM14 6l4 4" />
            ) : (
              <path d="M5 3h9l5 5v13H5zM14 3v5h5" />
            )}
          </svg>
          {scene.chosen_version_id
            ? t("scenes:chosen")
            : t(`common:codes.SceneStatus.${scene.status}`)}
        </span>
        {scene.draft_differs && <span>{t("scenes:draftDiffers")}</span>}
        {scene.chosen_unfinished && <span>{t("scenes:unfinished")}</span>}
      </span>
    );
  }

  function rows(items: SceneSummary[], ordered: boolean) {
    const position = new Intl.NumberFormat(i18n.language, {
      minimumIntegerDigits: 2,
      useGrouping: false,
    });
    return items.map((scene, index) => ({
      id: scene.id,
      title: scene.title,
      number: ordered ? position.format(index + 1) : "—",
      language: project.writing_language,
      description: status(scene),
      detail:
        scene.chosen_char_count != null
          ? t("scenes:chosenLength", { count: scene.chosen_char_count })
          : undefined,
    }));
  }
  useLayoutEffect(() => {
    if (!importing && restoreImportFocus.current) {
      restoreImportFocus.current = false;
      document
        .querySelector<HTMLElement>(
          "[data-manuscript-trigger], [data-manuscript-trigger-wrap] button",
        )
        ?.focus();
    }
  }, [importing]);

  if (importing) {
    return (
      <ManuscriptImport
        key={project.id}
        project={project.id}
        writingLanguage={project.writing_language}
        scenes={scenes}
        scenesLoading={list.isFetching}
        refreshScenes={() =>
          cache.invalidateQueries({
            queryKey: sceneKeys.list(project.id),
          })
        }
        onClose={() => {
          restoreImportFocus.current = true;
          setImporting(false);
        }}
        openScene={(id) => {
          setImporting(false);
          openDraft(id);
        }}
      />
    );
  }
  const sceneTabs = detail.data && mode === "plan" && (
    <nav className={styles.sceneTabs} aria-label={t("review:sceneViews")}>
      {tabs.map(([view, label]) => (
        <Link
          key={view}
          to={
            view === "review"
              ? reviewPath(detail.data.id)
              : scenePath(project.id, detail.data.id) +
                (view === "plan" ? "" : `?view=${view}`)
          }
          aria-current={
            (comparing
              ? "compare"
              : reviewing
                ? "review"
                : writing
                  ? "write"
                  : "plan") === view
              ? "page"
              : undefined
          }
        >
          {label}
        </Link>
      ))}
    </nav>
  );
  return (
    <ProjectPage
      layout={wide ? undefined : "scenes"}
      sidebar={
        wide ? undefined : (
          <>
            <QuietAction
              className={styles.sidebarToggle}
              aria-expanded={readingOrderOpen}
              aria-controls="scene-sidebar"
              onClick={() => setReadingOrderOpen((open) => !open)}
            >
              {t("scenes:readingOrder")}
            </QuietAction>
            <section
              ref={readingOrder}
              className={styles.sidebar}
              aria-labelledby="scene-reading-order"
              id="scene-sidebar"
              data-open={readingOrderOpen || undefined}
            >
              <div className={styles.titleLine}>
                <h2 id="scene-reading-order">{t("scenes:readingOrder")}</h2>
                <div className={styles.actions}>
                  {scenes.length > 0 && (
                    <div data-manuscript-trigger-wrap="">
                      <ActionMenu
                        label={t("manuscript-import:sceneMenu")}
                        align="end"
                        actions={[
                          {
                            id: "manuscript-import",
                            label: t("manuscript-import:title"),
                            onSelect: () => setImporting(true),
                          },
                        ]}
                      />
                    </div>
                  )}
                  {scenes.length > 0 && (
                    <QuietAction
                      onClick={() => {
                        setMode("order");
                        setOrderSaved(false);
                      }}
                    >
                      {t("scenes:adjust")}
                    </QuietAction>
                  )}
                  <QuietAction
                    disabled={!store}
                    onClick={() => setDialog("create")}
                  >
                    {t("scenes:add")}
                  </QuietAction>
                </div>
              </div>
              {list.isPending ? (
                <LoadingState />
              ) : list.error ? (
                <ErrorState
                  heading="h3"
                  message={list.error.message}
                  retry={() => void list.refetch()}
                />
              ) : (
                <>
                  <SelectionList
                    label={t("scenes:placedScenes")}
                    rows={rows(placed, true)}
                    selectedId={selected}
                    onSelect={selectScene}
                    keyboardNavigation
                    density="compact"
                    layout="scene"
                    empty={<p>{t("scenes:noPlaced")}</p>}
                  />
                  {unplaced.length > 0 && (
                    <section className={styles.unplaced}>
                      <h3>{t("scenes:unplaced")}</h3>
                      <SelectionList
                        label={t("scenes:unplaced")}
                        rows={rows(unplaced, false)}
                        selectedId={selected}
                        onSelect={selectScene}
                        keyboardNavigation
                        density="compact"
                        layout="scene"
                      />
                    </section>
                  )}
                </>
              )}
              <div className={styles.sidebarLinks}>
                <QuietAction onClick={() => setMode("deleted")}>
                  {t("scenes:recentlyDeleted")}
                </QuietAction>
                <QuietAction
                  disabled={!store || !scenes.length}
                  onClick={() => setExportOpen(true)}
                >
                  {t("scenes:exportReport")}
                </QuietAction>
                <QuietLink to={`/p/${project.id}/settings/writing`}>
                  {t("scenes:writingSettings")}
                </QuietLink>
              </div>
            </section>
          </>
        )
      }
    >
      <div className={styles.main}>
        {!reviewing && !writing && sceneTabs}
        <GroupingNotice
          projectId={project.id}
          changes={grouping}
          names={new Map(scenes.map(({ id, title }) => [id, title]))}
        />
        {justDeleted && mode !== "deleted" && (
          <Notice
            tone="success"
            action={
              <QuietAction
                data-restore-deleted-scene
                disabled={undoBusy}
                onClick={() => void undoDelete()}
              >
                {t("scenes:putBack")}
              </QuietAction>
            }
          >
            {t("scenes:deleteReceipt", { title: justDeleted.title })}
          </Notice>
        )}
        {undoError && <Notice tone="warning">{undoError}</Notice>}
        {mode === "deleted" ? (
          <RecentlyDeletedScenes
            placed={placed}
            onBack={() => setMode("plan")}
            onRestored={restored}
          />
        ) : list.isPending ? (
          <LoadingState />
        ) : !list.isError && !scenes.length && !routeScene ? (
          <EmptyState
            title={t("scenes:firstTitle")}
            description={t("scenes:firstHelp")}
            illustrated
            actions={
              <>
                <PrimaryAction
                  disabled={!store}
                  onClick={() => setDialog("create")}
                >
                  {t("scenes:newScene")}
                </PrimaryAction>
                <QuietAction
                  data-manuscript-trigger=""
                  onClick={() => setImporting(true)}
                >
                  {t("manuscript-import:title")}
                </QuietAction>
              </>
            }
          />
        ) : mode === "order" ? (
          <section className={styles.order}>
            <div className={styles.titleLine}>
              <h1 lang={project.writing_language}>
                {scenes.find(({ id }) => id === selected)?.title}
              </h1>
              {orderSaved && (
                <span className={styles.planReceipt} role="status">
                  {t("patterns:saved")}
                </span>
              )}
            </div>
            <div className={styles.planTabs}>
              <p className={styles.planHeading}>{t("scenes:plan")}</p>
            </div>
            <h2 className={styles.orderHeading}>{t("scenes:adjust")}</h2>
            <p>{t("scenes:orderHelp")}</p>
            {failure && <Notice tone="warning">{failure.message}</Notice>}
            <DataTable
              caption={t("scenes:readingOrder")}
              captionStyle="hidden"
              compact
              rows={[...placed, ...unplaced]}
              rowId={(scene) => scene.id}
              columns={[
                {
                  id: "position",
                  label: t("scenes:position"),
                  kind: "number",
                  cell: (scene) =>
                    scene.narrative_pos === null
                      ? t("scenes:unplaced")
                      : placed.indexOf(scene) + 1,
                },
                {
                  id: "scene",
                  label: t("scenes:sceneName"),
                  kind: "rowHeader",
                  cell: (scene) => (
                    <span lang={project.writing_language}>{scene.title}</span>
                  ),
                },
                { id: "status", label: t("scenes:status"), cell: status },
                {
                  id: "actions",
                  label: t("scenes:actions"),
                  kind: "actions",
                  cell: (scene) => {
                    const index = placed.indexOf(scene);
                    return (
                      <div
                        className={styles.actions}
                        id={`scene-order-${scene.id}`}
                        data-order-scene={scene.id}
                      >
                        {index > 0 && (
                          <QuietAction
                            data-order-action="up"
                            onClick={() =>
                              void move(scene, {
                                placed: true,
                                before_id: placed[index - 1]!.id,
                              })
                            }
                            disabled={Boolean(movement)}
                            aria-label={t("scenes:moveUpNamed", {
                              title: scene.title,
                            })}
                          >
                            {t("scenes:moveUp")}
                          </QuietAction>
                        )}
                        {index >= 0 && index < placed.length - 1 && (
                          <QuietAction
                            data-order-action="down"
                            onClick={() =>
                              void move(scene, {
                                placed: true,
                                before_id: placed[index + 2]?.id ?? null,
                              })
                            }
                            disabled={Boolean(movement)}
                            aria-label={t("scenes:moveDownNamed", {
                              title: scene.title,
                            })}
                          >
                            {t("scenes:moveDown")}
                          </QuietAction>
                        )}
                        <QuietAction
                          data-order-action="placement"
                          disabled={Boolean(movement)}
                          onClick={() =>
                            void move(scene, { placed: index < 0 })
                          }
                          aria-label={
                            index < 0
                              ? t("scenes:placeNamed", { title: scene.title })
                              : t("scenes:unplaceNamed", { title: scene.title })
                          }
                        >
                          {index < 0
                            ? t("scenes:placeInOrder")
                            : t("scenes:takeOut")}
                        </QuietAction>
                      </div>
                    );
                  },
                },
              ]}
            />
            <div className={styles.orderActions}>
              <PrimaryAction onClick={() => setMode("plan")}>
                {t("scenes:done")}
              </PrimaryAction>
            </div>
          </section>
        ) : detail.error && !detail.data ? (
          <ErrorState
            message={detail.error.message}
            retry={() => void detail.refetch()}
          />
        ) : !detail.data || !store ? (
          selected ? (
            <LoadingState />
          ) : null
        ) : reviewing ? (
          <SceneReview
            key={detail.data.id}
            scene={detail.data}
            scenes={scenes}
            store={store}
            preferredVersion={
              reviewChoices[detail.data.id] ??
              search.get("version") ??
              undefined
            }
            tabs={sceneTabs}
            reviewPath={reviewPath}
            onVersionChoice={(version) =>
              setReviewChoices((previous) => ({
                ...previous,
                [detail.data.id]: version,
              }))
            }
          />
        ) : writing ? (
          <SceneDraft
            scene={detail.data}
            store={store}
            onPlan={() => {
              focusPlan(detail.data!.id);
              show(detail.data!.id);
            }}
            onSceneSaved={update}
            comparing={comparing}
            readingOrder={scenes}
            sceneTabs={sceneTabs}
            onReview={(version) => {
              const id = detail.data.id;
              actionFocus.request(() =>
                document.querySelector<HTMLElement>(
                  `[data-scene-review-title="${id}"]`,
                ),
              );
              setReviewChoices((previous) => ({ ...previous, [id]: version }));
              void navigate(
                scenePath(project.id, id) +
                  `?view=review&version=${encodeURIComponent(version)}`,
              );
            }}
            onCompare={() =>
              void navigate(
                scenePath(project.id, detail.data!.id) + "?view=compare",
              )
            }
            onCompareScene={(id) =>
              void navigate(scenePath(project.id, id) + "?view=compare")
            }
            onWrite={() => openDraft(detail.data!.id)}
            sceneRefreshNotice={
              detail.error && (
                <Notice
                  tone="warning"
                  action={
                    <QuietAction onClick={() => void detail.refetch()}>
                      {t("common:retry")}
                    </QuietAction>
                  }
                >
                  {t("scenes:sceneRefreshFailed", {
                    message: detail.error.message,
                  })}
                </Notice>
              )
            }
          />
        ) : (
          <>
            {detail.error && (
              <Notice
                tone="warning"
                action={
                  <QuietAction onClick={() => void detail.refetch()}>
                    {t("common:retry")}
                  </QuietAction>
                }
              >
                {t("scenes:sceneRefreshFailed", {
                  message: detail.error.message,
                })}
              </Notice>
            )}
            {outline.error && (
              <ErrorState
                heading="h3"
                message={outline.error.message}
                retry={() => void outline.refetch()}
              />
            )}
            <ScenePlan
              key={detail.data.id}
              scene={detail.data}
              store={store}
              nodes={outline.data ?? []}
              onSaved={(scene) => {
                update(scene);
                void cache.invalidateQueries({
                  queryKey: outlineKeys.all(project.id),
                });
              }}
              onRename={() => setDialog(detail.data!)}
              onDelete={() => {
                setDeleteError(undefined);
                setDeleting(detail.data);
              }}
              onWrite={() => openDraft(detail.data!.id)}
              onCompare={() =>
                void navigate(
                  scenePath(project.id, detail.data!.id) + "?view=compare",
                )
              }
            />
          </>
        )}
      </div>
      {dialog && store && (
        <SceneNameDialog
          key={dialog === "create" ? "create" : dialog.id}
          project={project.id}
          existing={dialog === "create" ? undefined : dialog}
          placed={placed}
          nodes={outline.data ?? []}
          store={store}
          close={() => setDialog(undefined)}
          saved={(scene) => {
            const created = dialog === "create";
            update(scene);
            setDialog(undefined);
            if (created) show(scene.id);
          }}
          inspect={async () =>
            (await list.refetch({ throwOnError: true })).data ?? []
          }
        />
      )}
      {deleting && (
        <ConfirmDialog
          open
          destructive
          title={t("scenes:deleteTitle", { title: deleting.title })}
          description={t("scenes:deleteHelp")}
          confirmLabel={t("scenes:delete")}
          restoreFocus={actionFocus.restoreFocus}
          onOpenChange={(open) => {
            if (!open) setDeleting(undefined);
          }}
          onConfirm={remove}
        >
          {deleteError && <Notice tone="warning">{deleteError}</Notice>}
        </ConfirmDialog>
      )}
      {exportOpen && store && (
        <SceneExport
          scenes={scenes}
          store={store}
          onClose={() => setExportOpen(false)}
        />
      )}
      {routeScene && detail.error && !detail.data && (
        <Link to={scenePath(project.id)}>{t("scenes:back")}</Link>
      )}
    </ProjectPage>
  );
}
