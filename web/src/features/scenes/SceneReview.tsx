import {
  useInfiniteQuery,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router";
import { ApiError } from "../../api/errors";
import { keys } from "../../api/keys";
import { PrimaryAction, QuietAction, QuietLink } from "../../shared/Actions";
import { ConfirmDialog, Dialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import type { DraftStore } from "../../shared/draft-store";
import { isActiveRun, useRunPoller } from "../../shared/useRunPoller";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import {
  emptyRule,
  loadSettings,
  newRuleId,
  RuleEditor,
  ruleResource,
} from "../project-settings/public";
import {
  downloadReviewMarkdown,
  previewReviewMarkdown,
} from "../transfer/public";
import {
  listVersions,
  loadProse,
  loadVersion,
  proseLimit,
  proseResource,
  writeProse,
} from "./draft-data";
import type { ProseDraft, SceneVersion } from "./draft-data";
import { sceneKeys } from "./keys";
import {
  changeFinding,
  count,
  eraseReview,
  listReviews,
  previewReview,
  readReview,
  reviewParams,
  startReview,
  stopReview,
} from "./review-data";
import type {
  Finding,
  FindingState,
  ReviewRow,
  ReviewSource,
} from "./review-data";
import { ReviewMaterials } from "./ReviewMaterials";
import { ReviewCounts, ReviewResult } from "./ReviewResult";
import { Estimate, RunProgress, SceneRunCost } from "./SceneRunPreview";
import { SceneRuns } from "./SceneRuns";
import { scenePath, scopeFor } from "./scene-data";
import type { Scene, SceneSummary } from "./scene-data";
import styles from "./SceneReview.module.css";

const workingDraft = "working-draft";

export function SceneReview({
  scene,
  scenes,
  store,
  preferredVersion,
  tabs,
  reviewPath,
  onVersionChoice,
}: {
  scene: Scene;
  scenes: SceneSummary[];
  store: DraftStore;
  preferredVersion?: string;
  tabs: ReactNode;
  reviewPath: (scene: string) => string;
  onVersionChoice: (version: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const project = useProject();
  const account = useSignedInUser();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const [search, setSearch] = useSearchParams();
  const path = scenePath(project.id, scene.id);
  const [versionChoice, choose] = useState(preferredVersion);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [orderOpen, setOrderOpen] = useState(false);
  const [materialsOpen, setMaterialsOpen] = useState(false);
  const [exporting, setExporting] = useState<string>();
  const [erasing, setErasing] = useState<ReviewRow>();
  const [eraseFailure, setEraseFailure] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<ApiError | Error>();
  const [revision, setRevision] = useState(0);
  const [rule, setRule] = useState<string>();
  const [revising, setRevising] = useState<Finding>();
  const writingScope = useMemo(
    () => scopeFor(account.id, project.id, proseResource, scene.id),
    [account.id, project.id, scene.id],
  );
  const listKey = useMemo(
    () => keys.projectData(project.id, "reviews", scene.id),
    [project.id, scene.id],
  );
  const draftKey = sceneKeys.draft(project.id, scene.id);
  const versionKey = sceneKeys.versions(project.id, scene.id);
  const history = useInfiniteQuery({
    queryKey: listKey,
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      listReviews(api, project.id, scene.id, pageParam, signal),
    getNextPageParam: (page) => page.next_offset ?? undefined,
  });
  const rows = history.data?.pages.flatMap(({ items }) => items) ?? [];
  const activeRow = rows.find(isActiveRun);
  const selectedRun = search.get("run");
  const runId = selectedRun || activeRow?.id || "";
  const runKey = [...listKey, "run", runId];
  const detail = useRunPoller({
    queryKey: runKey,
    queryFn: ({ signal }) => readReview(api, project.id, runId, signal),
    enabled: Boolean(runId),
  });
  const run = detail.data?.scene_id === scene.id ? detail.data : undefined;
  const active = isActiveRun(run);
  const terminal = run && !active ? run.id : undefined;
  const resultHasText = run?.outcome === "clean" || run?.outcome === "findings";
  const handled = useRef<string>(undefined);
  const runVersionId = run?.version_id ?? "";
  const versions = useQuery({
    queryKey: versionKey,
    queryFn: ({ signal }) => listVersions(api, project.id, scene.id, signal),
  });
  const availableVersions = versions.data ?? [];
  const draft = useQuery({
    queryKey: draftKey,
    queryFn: ({ signal }) => loadProse(api, project.id, scene.id, signal),
  });
  const reviewedText = useQuery({
    queryKey: sceneKeys.version(project.id, scene.id, runVersionId),
    queryFn: ({ signal }) =>
      loadVersion(api, project.id, scene.id, runVersionId, signal),
    enabled: Boolean(run && !active && !run.erased_at && resultHasText),
  });
  const projectSettings = useQuery({
    queryKey: keys.projectData(project.id, "project", "settings"),
    queryFn: ({ signal }) => loadSettings(api, project.id, signal),
    enabled: run?.outcome === "findings",
  });

  useEffect(
    () =>
      store.subscribe((event) => {
        if (event.kind === "saved" || event.kind === "remote") {
          void cache.invalidateQueries({
            queryKey: sceneKeys.draft(project.id, scene.id),
          });
        }
        if (
          ["written", "saved", "discarded", "rebased", "remote"].includes(
            event.kind,
          )
        ) {
          setRevision((value) => value + 1);
        }
      }, writingScope),
    [cache, project.id, scene.id, store, writingScope],
  );

  useEffect(() => {
    if (terminal && terminal !== handled.current) {
      handled.current = terminal;
      void cache.invalidateQueries({ queryKey: listKey, exact: true });
      void cache.invalidateQueries({
        queryKey: sceneKeys.versions(project.id, scene.id),
        exact: true,
      });
    }
  }, [cache, terminal, listKey, project.id, scene.id]);

  useEffect(() => {
    if (!selectedRun && activeRow) {
      setSearch(
        (previous) => {
          const next = new URLSearchParams(previous);
          next.set("run", activeRow.id);
          return next;
        },
        { replace: true },
      );
    }
  }, [activeRow, selectedRun, setSearch]);

  function pendingDraft() {
    return store
      .list(account.id, writingScope)
      .find((entry) => entry.tabId === store.tabId);
  }
  const pending = pendingDraft();
  const draftText =
    typeof pending?.fields.text === "string"
      ? pending.fields.text
      : draft.data?.text;
  const draftLength = Array.from(draftText ?? "").length;
  const mayMatch = draftText?.trim()
    ? availableVersions.filter(({ char_count }) => char_count === draftLength)
    : [];
  const matchingTexts = useQueries({
    queries: mayMatch.map(({ id }) => ({
      queryKey: sceneKeys.version(project.id, scene.id, id),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        loadVersion(api, project.id, scene.id, id, signal),
      enabled: !runId,
    })),
  });
  const matchingVersion = matchingTexts.find(
    ({ data }) => data?.content.text === draftText,
  )?.data;
  const canReviewDraft = Boolean(
    draftText?.trim() &&
    matchingTexts.every(({ isSuccess }) => isSuccess) &&
    !matchingVersion,
  );
  const defaultVersion = [
    preferredVersion,
    scene.chosen_version_id,
    availableVersions[0]?.id,
  ].find((id) => availableVersions.some((version) => version.id === id));
  const version =
    versionChoice === workingDraft && matchingVersion
      ? matchingVersion.id
      : (versionChoice ??
        defaultVersion ??
        (canReviewDraft ? workingDraft : ""));
  const hasChoice =
    version === workingDraft
      ? canReviewDraft
      : availableVersions.some(({ id }) => id === version);

  async function confirmedDraft(signal: AbortSignal) {
    const snapshot = pendingDraft();
    if (snapshot?.retryRequired)
      throw new ApiError(409, "revision_conflict", t("review:draftConflict"));
    if (snapshot) {
      await store.save(snapshot, async () => {
        const saved = await writeProse(api, snapshot);
        cache.setQueryData<ProseDraft>(draftKey, (current) =>
          current && current.revision > saved.revision ? current : saved,
        );
        return saved.revision;
      });
    }
    signal.throwIfAborted();
    if (pendingDraft())
      throw new ApiError(409, "revision_conflict", t("review:draftConflict"));
    return loadProse(api, project.id, scene.id, signal);
  }

  const preview = useQuery({
    queryKey: [
      ...listKey,
      "preview",
      version,
      version === workingDraft ? revision : 0,
      version === workingDraft ? draft.data?.revision : undefined,
      scene.revision,
    ],
    queryFn: async ({ signal }) => {
      const source: ReviewSource =
        version === workingDraft
          ? { draft_revision: (await confirmedDraft(signal)).revision }
          : { version_id: version };
      return {
        source,
        preview: await previewReview(api, project.id, scene.id, source, signal),
      };
    },
    enabled: !runId && !historyOpen && hasChoice && history.isSuccess,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const send = preview.data?.preview;

  function showRun(id?: string) {
    setFailure(undefined);
    setHistoryOpen(false);
    setSearch(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (id) next.set("run", id);
        else next.delete("run");
        return next;
      },
      { replace: true },
    );
  }

  function errorFrom(error: unknown) {
    return error instanceof Error ? error : new Error(t("errors:unexpected"));
  }

  async function start() {
    if (
      !preview.data ||
      preview.isFetching ||
      !send?.usable_model ||
      !send.available ||
      busy ||
      activeRow ||
      !hasChoice ||
      (version === workingDraft && pendingDraft())
    )
      return;
    setBusy(true);
    setFailure(undefined);
    try {
      const started = await startReview(
        api,
        project.id,
        scene.id,
        preview.data.source,
      );
      showRun(started.id);
      void cache.invalidateQueries({ queryKey: listKey, exact: true });
      void cache.invalidateQueries({ queryKey: versionKey, exact: true });
    } catch (error) {
      if (
        error instanceof ApiError &&
        error.code === "revision_conflict" &&
        typeof error.params.run_id === "string"
      ) {
        showRun(error.params.run_id);
      } else {
        setFailure(errorFrom(error));
        const refreshed = await history.refetch();
        const running = refreshed.data?.pages[0]?.items.find(isActiveRun);
        if (running) showRun(running.id);
      }
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    if (!run || busy) return;
    setBusy(true);
    setFailure(undefined);
    try {
      await stopReview(api, project.id, run.id);
      await Promise.all([history.refetch(), detail.refetch()]);
    } catch (error) {
      setFailure(errorFrom(error));
    } finally {
      setBusy(false);
    }
  }

  async function updateFinding(finding: Finding, state: FindingState) {
    if (!run || busy) return false;
    setBusy(true);
    setFailure(undefined);
    try {
      await changeFinding(api, project.id, run.id, finding.id, state);
      const next = await detail.refetch();
      return (
        next.data?.findings.some(
          ({ id, state: current }) => id === finding.id && current === state,
        ) ?? false
      );
    } catch (error) {
      setFailure(errorFrom(error));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function erase() {
    if (!erasing) return false;
    setEraseFailure(undefined);
    try {
      await eraseReview(api, project.id, erasing.id);
      await cache.invalidateQueries({ queryKey: listKey });
      setErasing(undefined);
    } catch (error) {
      setEraseFailure(errorFrom(error).message);
      return false;
    }
  }

  function openRule(finding: Finding) {
    const resourceId = `review-${finding.id}`;
    const scope = scopeFor(account.id, project.id, ruleResource, resourceId);
    if (
      !store.list(account.id, scope).some(({ tabId }) => tabId === store.tabId)
    ) {
      store.write(scope, 0, project.name, {
        text: {
          before: emptyRule.text,
          value: t("review:ruleSeed", {
            quote: finding.quote,
            note: finding.note,
          }).slice(0, 500),
        },
        applies_to: { before: emptyRule.applies_to, value: "logic" },
      });
    }
    setRule(resourceId);
  }

  function versionLabel(version?: SceneVersion) {
    return version
      ? t("review:version", {
          number: version.version_number,
          title: version.title ?? "",
        })
      : t("review:versionUnavailable");
  }

  function status(row: ReviewRow) {
    if (
      row.erased_at ||
      (versions.isSuccess &&
        !versions.isFetching &&
        !isActiveRun(row) &&
        !availableVersions.some(({ id }) => id === row.version_id))
    )
      return t("review:erased");
    if (row.outcome === "findings")
      return t("review:withFindings", { count: count(row.counts.kept) });
    if (row.outcome === "clean") return t("review:clean");
    if (row.outcome === "unusable" || row.status === "failed")
      return t("review:unusable");
    if (row.status === "cancelled") return t("review:stopped");
    return row.status === "interrupted"
      ? t("review:interrupted")
      : t("review:running");
  }

  const date = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  const versionRecord = availableVersions.find(({ id }) => id === runVersionId);
  const label = versionLabel(versionRecord ?? reviewedText.data);
  const versionGone = resultHasText
    ? reviewedText.error instanceof ApiError &&
      reviewedText.error.status === 404
    : !active && versions.isSuccess && !versions.isFetching && !versionRecord;
  const erased = Boolean(
    run &&
    (run.erased_at ||
      versionGone ||
      (run.findings.length &&
        run.findings.every(({ quote }) => quote === null))),
  );
  const isPrevious = Boolean(
    run &&
    reviewedText.data &&
    run.version_id !== scene.chosen_version_id &&
    draftText !== reviewedText.data.content.text,
  );
  const refusal = preview.error ?? failure;
  const conflict =
    refusal instanceof ApiError &&
    refusal.code === "revision_conflict" &&
    !refusal.params.run_id;
  const edit =
    revising && reviewedText.data
      ? {
          tool: "scene_revise" as const,
          title: label,
          text: reviewedText.data.content.text,
          reference: { base_version_id: reviewedText.data.id },
          previousInstruction: t("review:instructionSeed", {
            quote: revising.quote,
            note: revising.note,
          }),
          instructionDraftId: `${scene.id}:review:${revising.id}`,
        }
      : undefined;

  return (
    <div className={styles.screen}>
      <header className={styles.header}>
        {search.has("run") && (
          <QuietAction
            aria-expanded={orderOpen}
            aria-controls="review-order"
            onClick={() => setOrderOpen(!orderOpen)}
          >
            {t("review:readingOrder")}
          </QuietAction>
        )}
        <h1
          tabIndex={-1}
          data-scene-review-title={scene.id}
          lang={project.writing_language}
        >
          {scene.title}
        </h1>
        {tabs}
        <div className={styles.actions}>
          {run && !historyOpen && (
            <span>
              <SceneRunCost {...run} active={active} total />
            </span>
          )}
          {run && !active && !historyOpen && (
            <QuietAction onClick={() => setExporting(run.id)}>
              {t("review:export")}
            </QuietAction>
          )}
          <QuietAction
            aria-pressed={historyOpen}
            onClick={() => setHistoryOpen(!historyOpen)}
          >
            {t("review:history")}
          </QuietAction>
          {(runId || historyOpen) && !active && (
            <QuietAction
              onClick={() => showRun(activeRow?.id)}
              disabled={detail.isFetching && !run}
            >
              {activeRow ? t("review:running") : t("review:newReview")}
            </QuietAction>
          )}
        </div>
      </header>
      <nav
        id="review-order"
        hidden={!orderOpen || !search.has("run")}
        aria-label={t("review:readingOrder")}
        className={styles.order}
      >
        <ul>
          {scenes.map((entry) => (
            <li key={entry.id}>
              <QuietLink
                to={reviewPath(entry.id)}
                aria-current={entry.id === scene.id ? "page" : undefined}
                lang={project.writing_language}
              >
                {entry.title}
              </QuietLink>
            </li>
          ))}
        </ul>
      </nav>
      {historyOpen ? (
        <section className={styles.sheet}>
          <h2>{t("review:history")}</h2>
          {history.isPending && <LoadingState />}
          {history.error && (
            <ErrorState
              message={history.error.message}
              retry={() => void history.refetch()}
            />
          )}
          {history.isSuccess && !rows.length && <p>{t("review:noHistory")}</p>}
          {!!rows.length && (
            <div className={styles.table}>
              <table>
                <thead>
                  <tr>
                    <th scope="col">{t("review:time")}</th>
                    <th scope="col">{t("review:versionLabel")}</th>
                    <th scope="col">{t("review:status")}</th>
                    <th scope="col">{t("review:cost")}</th>
                    <th scope="col">{t("review:actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id}>
                      <td>
                        <time dateTime={row.created_at}>
                          {date.format(new Date(row.created_at))}
                        </time>
                      </td>
                      <td>
                        {versionLabel(
                          availableVersions.find(
                            ({ id }) => id === row.version_id,
                          ),
                        )}
                      </td>
                      <td>{status(row)}</td>
                      <td>
                        <SceneRunCost
                          {...row}
                          active={isActiveRun(row)}
                          total
                        />
                      </td>
                      <td>
                        <div className={styles.actions}>
                          <QuietAction onClick={() => showRun(row.id)}>
                            {t("review:openResult")}
                          </QuietAction>
                          {!isActiveRun(row) && (
                            <>
                              <QuietAction onClick={() => setExporting(row.id)}>
                                {t("review:export")}
                              </QuietAction>
                              {!row.erased_at && (
                                <QuietAction
                                  onClick={() => {
                                    setEraseFailure(undefined);
                                    setErasing(row);
                                  }}
                                >
                                  {t("review:erase")}
                                </QuietAction>
                              )}
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {history.hasNextPage && (
            <QuietAction
              disabled={history.isFetching}
              onClick={() => void history.fetchNextPage()}
            >
              {t("review:more")}
            </QuietAction>
          )}
        </section>
      ) : runId ? (
        <>
          {failure && <Notice tone="warning">{failure.message}</Notice>}
          {detail.error && (
            <ErrorState
              message={detail.error.message}
              retry={() => void detail.refetch()}
            />
          )}
          {!run && !detail.error && <LoadingState />}
          {run && active && (
            <section className={styles.sheet}>
              <div className={styles.running}>
                <h2 aria-label={t("review:running")}>
                  <RunProgress label={t("review:running")} active />
                </h2>
                <QuietAction disabled={busy} onClick={() => void stop()}>
                  {t("review:stop")}
                </QuietAction>
              </div>
              <p>{t("review:runningScope", { version: label })}</p>
            </section>
          )}
          {run && !active && (
            <>
              <div className={styles.scope}>
                <div className={styles.actions}>
                  <strong>{t("review:basedOn")}</strong>
                  {Array.isArray(run.manifest.block_sizes) && !erased && (
                    <QuietAction onClick={() => setMaterialsOpen(true)}>
                      {t("review:showMaterials")}
                    </QuietAction>
                  )}
                </div>
                <span>
                  <ReviewCounts run={run} />
                </span>
              </div>
              {erased ? (
                <section className={styles.sheet}>
                  <p>{t("review:erased")}</p>
                </section>
              ) : run.outcome === "unusable" || run.status === "failed" ? (
                <section className={styles.sheet}>
                  <h2>{t("review:unusable")}</h2>
                  <p>{t("review:unusableHelp")}</p>
                  <QuietAction onClick={() => showRun()}>
                    {t("review:newReview")}
                  </QuietAction>
                </section>
              ) : ["cancelled", "interrupted"].includes(run.status) ? (
                <section className={styles.sheet}>
                  <h2>{status(run)}</h2>
                </section>
              ) : reviewedText.error ? (
                <ErrorState
                  message={reviewedText.error.message}
                  retry={() => void reviewedText.refetch()}
                />
              ) : !reviewedText.data ||
                (projectSettings.isPending && run.outcome === "findings") ? (
                projectSettings.error ? (
                  <ErrorState
                    message={projectSettings.error.message}
                    retry={() => void projectSettings.refetch()}
                  />
                ) : (
                  <LoadingState />
                )
              ) : (
                <ReviewResult
                  key={run.id}
                  run={run}
                  text={reviewedText.data.content.text}
                  version={label}
                  language={project.writing_language}
                  previous={isPrevious}
                  rigour={projectSettings.data?.rigour?.logic ?? "medium"}
                  updating={busy}
                  change={updateFinding}
                  rule={openRule}
                  revise={setRevising}
                />
              )}
            </>
          )}
        </>
      ) : (
        <section className={styles.sheet}>
          <h2>{t("review:initialHeading")}</h2>
          {(versions.isPending || draft.isPending || history.isPending) && (
            <LoadingState />
          )}
          {(versions.error || draft.error || history.error) && (
            <ErrorState
              message={
                (versions.error ?? draft.error ?? history.error)?.message ??
                t("errors:unexpected")
              }
              retry={() =>
                void Promise.all([
                  versions.refetch(),
                  draft.refetch(),
                  history.refetch(),
                ])
              }
            />
          )}
          {availableVersions.length > 0 ||
          canReviewDraft ||
          version === workingDraft ? (
            <label className={styles.versionPicker}>
              <strong>{t("review:pickVersion")}</strong>
              <select
                value={version}
                onChange={(event) => {
                  const id = event.currentTarget.value;
                  choose(id);
                  onVersionChoice(id);
                  setSearch(
                    (previous) => {
                      const next = new URLSearchParams(previous);
                      next.set("version", id);
                      return next;
                    },
                    { replace: true },
                  );
                  setFailure(undefined);
                }}
              >
                {availableVersions.map((entry) => (
                  <option
                    key={entry.id}
                    value={entry.id}
                    lang={project.writing_language}
                  >
                    {versionLabel(entry)}
                  </option>
                ))}
                {(canReviewDraft || version === workingDraft) && (
                  <option value={workingDraft}>
                    {t("review:workingDraft")}
                  </option>
                )}
                {!hasChoice && version !== workingDraft && (
                  <option value={version}>
                    {t("review:versionUnavailable")}
                  </option>
                )}
              </select>
            </label>
          ) : (
            versions.isSuccess &&
            draft.isSuccess && <p>{t("review:noVersion")}</p>
          )}
          {refusal && (
            <Notice
              tone="warning"
              action={
                conflict ? (
                  <QuietLink to={path + "?view=write"}>
                    {t("review:resolveDraft")}
                  </QuietLink>
                ) : (
                  <QuietAction
                    onClick={() => {
                      setFailure(undefined);
                      void preview.refetch();
                    }}
                  >
                    {t("common:retry")}
                  </QuietAction>
                )
              }
            >
              {refusal.message}
              {refusal instanceof ApiError &&
                refusal.code === "scenes.notes_too_long" && (
                  <>
                    {" "}
                    <QuietLink to={path}>{t("review:tabs.plan")}</QuietLink>
                  </>
                )}
              {refusal instanceof ApiError &&
                refusal.code === "review.text_too_long" && (
                  <>
                    {" "}
                    <QuietLink to={path + "?view=write"}>
                      {t("review:tabs.write")}
                    </QuietLink>
                  </>
                )}
              {refusal instanceof ApiError &&
                refusal.code === "scenes.context_too_large" && (
                  <>
                    {" "}
                    <QuietLink to={`/p/${project.id}/settings/writing`}>
                      {t("review:writingSettings")}
                    </QuietLink>
                  </>
                )}
            </Notice>
          )}
          {hasChoice && preview.isFetching && <LoadingState />}
          {send && (
            <>
              {send.long_text_warning && (
                <Notice tone="warning">
                  {t("review:longText", {
                    count: send.text_characters,
                    limit: proseLimit,
                  })}
                </Notice>
              )}
              <ReviewMaterials
                blocks={send.blocks}
                cuts={send.cut_details}
                characters={send.text_characters}
              />
              <div className={styles.startFooter}>
                <Estimate
                  quote={
                    "quote" in send
                      ? send.quote
                      : {
                          low: send.expected_low_usd,
                          high: send.expected_high_usd,
                          ceiling: send.ceiling_usd,
                          unit: "USD",
                        }
                  }
                />
                <PrimaryAction
                  disabled={
                    !send.available ||
                    !send.usable_model ||
                    preview.isFetching ||
                    busy ||
                    Boolean(refusal)
                  }
                  onClick={() => void start()}
                >
                  {t("review:start")}
                </PrimaryAction>
              </div>
              {!send.usable_model && (
                <Notice
                  tone="warning"
                  action={
                    <QuietLink to="/me/keys">{t("review:keys")}</QuietLink>
                  }
                >
                  {t("review:noModel")}
                </Notice>
              )}
            </>
          )}
        </section>
      )}
      {run && materialsOpen && (
        <Dialog
          title={t("review:showMaterials")}
          open
          wide
          scrollBody
          onOpenChange={setMaterialsOpen}
        >
          <ReviewMaterials
            blocks={run.manifest.block_sizes}
            cuts={run.manifest.cut_details}
            characters={run.manifest.text_characters}
          />
        </Dialog>
      )}
      {erasing && (
        <ConfirmDialog
          open
          destructive
          title={t("review:eraseTitle")}
          description={t("review:eraseDescription")}
          onOpenChange={(open) => {
            if (!open) setErasing(undefined);
          }}
          confirmLabel={t("review:erase")}
          onConfirm={erase}
        >
          {eraseFailure && <Notice tone="warning">{eraseFailure}</Notice>}
        </ConfirmDialog>
      )}
      {exporting && (
        <ReviewExport
          key={exporting}
          id={exporting}
          close={() => setExporting(undefined)}
        />
      )}
      {rule && (
        <RuleEditor
          key={rule}
          ruleId={newRuleId}
          draftId={rule}
          initial={emptyRule}
          store={store}
          close={() => setRule(undefined)}
          saved={() => setRule(undefined)}
          refresh={() => {
            void cache.invalidateQueries({
              queryKey: keys.projectData(project.id, "rules"),
            });
          }}
        />
      )}
      {edit && (
        <SceneRuns
          scene={scene}
          edit={edit}
          editOnly
          onEditClose={() => setRevising(undefined)}
          onEditAccepted={() => void navigate(path + "?view=compare")}
        />
      )}
    </div>
  );
}

function ReviewExport({ id, close }: { id: string; close: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const path = reviewParams(project.id, id);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string>();
  const markdown = useQuery({
    queryKey: keys.projectData(project.id, "reviews", "markdown", id),
    queryFn: ({ signal }) => previewReviewMarkdown(api, path, signal),
    gcTime: 0,
    retry: false,
  });

  async function download() {
    if (busy) return;
    setBusy(true);
    setFailure(undefined);
    try {
      await downloadReviewMarkdown(api, path);
    } catch (error) {
      setFailure(
        error instanceof ApiError ? error.message : t("review:downloadFailed"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open
      wide
      scrollBody
      busy={busy}
      title={t("review:exportTitle")}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      actions={
        <>
          <QuietAction disabled={busy} onClick={close}>
            {t("patterns:close")}
          </QuietAction>
          <PrimaryAction
            disabled={busy || !markdown.isSuccess}
            onClick={() => void download()}
          >
            {t("review:download")}
          </PrimaryAction>
        </>
      }
    >
      {markdown.isPending && <LoadingState />}
      {markdown.error && (
        <ErrorState
          message={markdown.error.message}
          retry={() => void markdown.refetch()}
        />
      )}
      {failure && <Notice tone="warning">{failure}</Notice>}
      {markdown.data && (
        <pre
          className={styles.markdown}
          tabIndex={0}
          aria-label={t("review:exportTitle")}
        >
          {markdown.data}
        </pre>
      )}
    </Dialog>
  );
}
