import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { isActiveRun, useRunPoller } from "../../shared/useRunPoller";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { useHelpDraft } from "../assist/public";
import { sceneKeys } from "./keys";
import {
  isSceneEdit,
  readSceneRun,
  readSceneRuns,
  previewSceneRun,
  startSceneRun,
  stopSceneRun,
} from "./run-data";
import type { SceneEdit, SceneRun, SceneRunRequest } from "./run-data";
import type { Scene } from "./scene-data";
import {
  EditBaseText,
  Estimate,
  SceneRunCost,
  SceneRunPreview,
} from "./SceneRunPreview";
import type { BudgetQuestion } from "./SceneRunPreview";
import styles from "./SceneRuns.module.css";

type Receipt = { session: string; previous: string | null };
type Review = { request: SceneRunRequest; receipt: Receipt };
type SentRun = Pick<SceneRun, "id" | "created_at" | "input" | "tool">;
type RunHint = Omit<SentRun, "input">;
const historyPageSize = 50;

function sceneToolTitle(t: TFunction, tool: string) {
  switch (tool) {
    case "scene_approaches":
      return t("scenes:runAskApproaches");
    case "scene_revise":
      return t("scenes:reviseText");
    case "scene_continue":
      return t("scenes:continueText");
    default:
      return t("scenes:runWriting");
  }
}

function loadReceipt(key: string): Receipt | undefined {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(key) ?? "null");
    if (
      value &&
      typeof value === "object" &&
      "session" in value &&
      typeof value.session === "string" &&
      "previous" in value &&
      (value.previous === null || typeof value.previous === "string")
    )
      return { session: value.session, previous: value.previous };
  } catch {
    // The scene's server-side run history still works without browser storage.
  }
}

function matchesEdit(run: SentRun, edit: SceneEdit) {
  if (run.tool !== edit.tool) return false;
  return "base_version_id" in edit.reference
    ? run.input.base_version_id === edit.reference.base_version_id
    : run.input.draft_revision === edit.reference.draft_revision;
}

export function SceneRuns({
  scene,
  compare,
  hasVersions = false,
  planDirty = false,
  onCompare,
  onWriting,
  edit,
  onEditClose,
  onEditAccepted,
  onEditRefresh,
  editRefreshing,
  editOnly,
}: {
  scene: Scene;
  compare?: boolean;
  hasVersions?: boolean;
  planDirty?: boolean;
  onCompare?: () => void;
  onWriting?: (run: SceneRun | undefined) => void;
  edit?: SceneEdit;
  onEditClose?: () => void;
  onEditAccepted?: () => void;
  onEditRefresh?: () => void;
  editRefreshing?: boolean;
  editOnly?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const project = useProject();
  const account = useSignedInUser();
  const cache = useQueryClient();
  const storageKey = `inkstage:scene-run:${account.id}:${project.id}:${scene.id}`;
  const [receipt, setReceipt] = useState(() => loadReceipt(storageKey));
  const [selected, setSelected] = useState<string>();
  const [selectedApproach, setSelectedApproach] = useState<string>();
  const [detailsOpen, setDetailsOpen] = useState<boolean>();
  const [intent, setIntent] = useState<"approaches" | "direction">();
  const [review, setReview] = useState<Review>();
  const reviewOpener = useRef<HTMLElement | null>(null);
  const [recovered, setRecovered] = useState(false);
  const draftScope = {
    accountId: account.id,
    projectId: project.id,
    resource: "scene-run-instruction",
  };
  const approachesDraft = useHelpDraft<{ instruction: string }>(
    { ...draftScope, resourceId: `${scene.id}:approaches` },
    t("scenes:runAskApproaches"),
  );
  const directionDraft = useHelpDraft<{ instruction: string; target: string }>(
    { ...draftScope, resourceId: `${scene.id}:direction` },
    t("scenes:runAskDirection"),
  );
  const reviseDraft = useHelpDraft<{ instruction: string }>(
    { ...draftScope, resourceId: `${scene.id}:revise` },
    t("scenes:reviseText"),
  );
  const continueDraft = useHelpDraft<{ instruction: string }>(
    { ...draftScope, resourceId: `${scene.id}:continue` },
    t("scenes:continueText"),
  );
  const editDraft = edit?.tool === "scene_revise" ? reviseDraft : continueDraft;
  const editInstruction =
    editDraft.fields.instruction ?? edit?.previousInstruction ?? "";
  const inputDraft = intent === "direction" ? directionDraft : approachesDraft;
  const instruction = inputDraft.fields.instruction ?? "";
  const defaultTarget = scene.brief.target_length?.toString() ?? "";
  const target = directionDraft.fields.target ?? defaultTarget;
  const [budgetQuestion, setBudgetQuestion] = useState<BudgetQuestion>();
  const [failure, setFailure] = useState<string>();
  const [submitting, setSubmitting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const submittingNow = useRef(false);
  const stoppingNow = useRef(false);

  const historyKey = sceneKeys.runs(project.id, scene.id);
  const acceptedKey = [...historyKey, "accepted-run"];
  const history = useInfiniteQuery({
    queryKey: historyKey,
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      readSceneRuns(
        api,
        project.id,
        scene.id,
        { offset: pageParam, limit: historyPageSize },
        signal,
      ),
    getNextPageParam: (page, _pages, offset) =>
      page.length === historyPageSize ? offset + historyPageSize : undefined,
  });
  const historyRows = history.data?.pages.flat() ?? [];
  const approachHistoryKey = [...historyKey, "approaches"];
  const approaches = useQuery({
    queryKey: approachHistoryKey,
    enabled: Boolean(compare),
    queryFn: ({ signal }) =>
      readSceneRuns(
        api,
        project.id,
        scene.id,
        { tool: "scene_approaches", has_options: true, limit: 1 },
        signal,
      ),
  });
  const lookup = useQuery({
    queryKey: [...historyKey, "receipt", receipt?.session],
    enabled: Boolean(receipt) && !submitting && !review,
    queryFn: ({ signal }) =>
      readSceneRuns(
        api,
        project.id,
        scene.id,
        { session_id: receipt?.session, limit: 1 },
        signal,
      ),
    staleTime: 0,
  });
  const found = lookup.data?.[0];
  const newest = historyRows[0];
  // Acceptance may switch from the plan to compare before history catches up.
  const accepted = cache.getQueryData<RunHint>(acceptedKey);
  const newestKnown =
    !accepted ||
    historyRows.some(({ id }) => id === accepted.id) ||
    (newest && Date.parse(newest.created_at) > Date.parse(accepted.created_at))
      ? newest
      : accepted;
  const running = historyRows.find(isActiveRun);
  const currentId = selected ?? found?.id ?? running?.id ?? newestKnown?.id;
  const progress = useRunPoller<SceneRun>({
    queryKey: sceneKeys.run(project.id, scene.id, currentId ?? ""),
    queryFn: ({ signal }) => readSceneRun(api, project.id, currentId!, signal),
    enabled: Boolean(currentId),
  });
  const latestApproach = approaches.data?.[0];
  const approachId = selectedApproach ?? latestApproach?.id;
  const approach = useQuery({
    queryKey: sceneKeys.run(project.id, scene.id, approachId ?? ""),
    enabled: Boolean(compare && approachId && approachId !== currentId),
    queryFn: ({ signal }) => readSceneRun(api, project.id, approachId!, signal),
  });
  const approachRun = approachId === currentId ? progress.data : approach.data;
  const active = progress.data
    ? isActiveRun(progress.data)
    : isActiveRun(running);
  const current = progress.data;
  const writesProse =
    current && (current.tool === "scene_write" || isSceneEdit(current.tool));
  const writing = active && writesProse ? current : undefined;
  const approachIds = Array.isArray(writing?.input.approach_item_ids)
    ? writing.input.approach_item_ids.filter(
        (value): value is string => typeof value === "string",
      )
    : [];
  const queue = Array.from(
    { length: writing?.writing?.total ?? (approachIds.length || 1) },
    (_, index) => {
      const item = approachRun?.items.find(
        ({ id }) => id === approachIds[index],
      );
      return typeof item?.content.title === "string"
        ? item.content.title
        : t("scenes:runQueueEntry", { index: index + 1 });
    },
  );
  const runStatus = current?.status;
  const position = current?.writing?.position;
  useEffect(() => onWriting?.(writing), [onWriting, writing]);
  useEffect(() => {
    if (runStatus === undefined) return;
    void cache.invalidateQueries({
      queryKey: sceneKeys.versions(project.id, scene.id),
    });
    if (runStatus !== "running" && runStatus !== "queued") {
      void cache.invalidateQueries({
        queryKey: sceneKeys.runs(project.id, scene.id),
        type: "active",
        exact: true,
      });
      if (current?.tool === "scene_approaches")
        void cache.invalidateQueries({
          queryKey: [...sceneKeys.runs(project.id, scene.id), "approaches"],
        });
    }
  }, [
    cache,
    currentId,
    current?.tool,
    runStatus,
    position,
    project.id,
    scene.id,
  ]);

  function remember(next?: Receipt) {
    setReceipt(next);
    try {
      if (next) sessionStorage.setItem(storageKey, JSON.stringify(next));
      else sessionStorage.removeItem(storageKey);
    } catch {
      // The project lock and previous run id still guard against a duplicate.
    }
  }

  function clearAcceptedInstruction(run: SentRun) {
    if (run.tool === "scene_approaches") {
      approachesDraft.discardIf(
        ({ instruction }) =>
          (instruction?.trim() || null) === (run.input.author_note ?? null),
      );
    } else if (
      run.tool === "scene_write" &&
      typeof run.input.direction === "string"
    ) {
      directionDraft.discardIf(({ instruction, target }) => {
        const length = target ?? defaultTarget;
        return (
          instruction?.trim() === run.input.direction &&
          (length ? Number(length) : null) === (run.input.target_length ?? null)
        );
      });
    } else if (isSceneEdit(run.tool)) {
      const draft = run.tool === "scene_revise" ? reviseDraft : continueDraft;
      draft.discardIf(
        ({ instruction }) =>
          (instruction?.trim() || null) === (run.input.instruction ?? null),
      );
    }
  }

  function rememberAcceptedRun({ id, created_at, tool }: SentRun) {
    cache.setQueryData<RunHint>(acceptedKey, { id, created_at, tool });
  }

  const acceptRecoveredRun = useEffectEvent((run: SentRun) => {
    rememberAcceptedRun(run);
    const sameEdit = edit && matchesEdit(run, edit);
    if (!edit || sameEdit) clearAcceptedInstruction(run);
    setSelected(run.id);
    remember();
    void cache.invalidateQueries({ queryKey: historyKey, exact: true });
    if (sameEdit) {
      onEditAccepted?.();
      onEditClose?.();
    } else {
      setRecovered(true);
    }
  });
  useEffect(() => {
    if (
      found &&
      approachesDraft.ready &&
      directionDraft.ready &&
      reviseDraft.ready &&
      continueDraft.ready
    )
      acceptRecoveredRun(found);
  }, [
    found,
    approachesDraft.ready,
    directionDraft.ready,
    reviseDraft.ready,
    continueDraft.ready,
  ]);

  const busy = Boolean(active || (running && running.id !== current?.id));
  const checking = Boolean(receipt && !found && !lookup.isSuccess);
  function openReview(request: SceneRunRequest) {
    if (!history.isSuccess || planDirty || busy || checking) return;
    if (!intent && document.activeElement instanceof HTMLElement)
      reviewOpener.current = document.activeElement;
    setFailure(undefined);
    setBudgetQuestion(undefined);
    setIntent(undefined);
    setReview({
      request,
      receipt:
        receipt && !found
          ? receipt
          : {
              session: newReceiptId(),
              previous: newestKnown?.id ?? null,
            },
    });
  }

  async function submit(
    request: SceneRunRequest,
    digest: string,
    confirmation?: string,
  ) {
    if (!review || submittingNow.current) return;
    submittingNow.current = true;
    setSubmitting(true);
    setFailure(undefined);
    remember(review.receipt);
    try {
      const run = await startSceneRun(
        api,
        project.id,
        scene.id,
        request,
        review.receipt.session,
        review.receipt.previous,
        digest,
        confirmation,
      );
      rememberAcceptedRun(run);
      clearAcceptedInstruction(run);
      remember();
      setSelected(run.id);
      if (request.tool === "scene_approaches") setSelectedApproach(undefined);
      setReview(undefined);
      setBudgetQuestion(undefined);
      void cache.invalidateQueries({ queryKey: historyKey });
      if (isSceneEdit(run.tool)) {
        onEditAccepted?.();
        onEditClose?.();
      } else {
        onCompare?.();
      }
    } catch (error) {
      const message =
        error instanceof ApiError
          ? error.message
          : t("scenes:runOutcomeUnknown");
      const budget =
        error instanceof ApiError && error.code === "scenes.budget_reached"
          ? budgetDetails(error.params)
          : undefined;
      if (budget) {
        remember();
        setBudgetQuestion(budget);
      } else {
        const known =
          error instanceof ApiError && error.status > 0 && error.status < 500;
        if (known) remember();
        const foundId =
          error instanceof ApiError ? error.params.run_id : undefined;
        if (typeof foundId === "string") setSelected(foundId);
        setReview(undefined);
        setBudgetQuestion(undefined);
        if (known) setFailure(message);
        void cache.invalidateQueries({ queryKey: historyKey });
      }
    } finally {
      submittingNow.current = false;
      setSubmitting(false);
    }
  }

  async function stop() {
    if (!current || stoppingNow.current) return;
    stoppingNow.current = true;
    setStopping(true);
    setFailure(undefined);
    try {
      await stopSceneRun(api, project.id, current.id);
    } catch (error) {
      setFailure(
        error instanceof ApiError ? error.message : t("drafts:actionFailed"),
      );
    } finally {
      void progress.refetch();
      stoppingNow.current = false;
      setStopping(false);
    }
  }

  const blocked = !history.isSuccess || busy || planDirty || checking;
  const showRunOutcome = Boolean(
    compare &&
    writesProse &&
    !active &&
    (current.status !== "succeeded" || current.partial),
  );
  const runResult = current && (
    <section className={styles.runResult}>
      <div className={styles.actions}>
        <h2>{sceneToolTitle(t, current.tool)}</h2>
        <span role="status">
          {t(`common:codes.RunStatus.${current.status}`)}
        </span>
        {active && (
          <QuietAction disabled={stopping} onClick={() => void stop()}>
            {t("scenes:runStop")}
          </QuietAction>
        )}
      </div>
      {current.tool !== "scene_approaches" ||
      approachRun?.id !== current.id ||
      active ? (
        <p>
          <SceneRunCost {...current} active={active} />
        </p>
      ) : null}
      {current.partial && (
        <Notice tone="warning">{t("scenes:runPartial")}</Notice>
      )}
      {current.error_message && (
        <Notice tone="warning">{current.error_message}</Notice>
      )}
      {current.tool === "scene_approaches" &&
        !active &&
        current.items.some(({ kind }) => kind === "option") && (
          <Notice tone="success" density="compact">
            {t("scenes:runApproachesReady")}
          </Notice>
        )}
      {writesProse &&
        (current.status === "failed" ||
          (!active && current.status !== "succeeded" && !current.partial)) && (
          <p>{t("scenes:runNoVersion")}</p>
        )}
      {writing &&
        !writing.writing?.text &&
        (writing.writing?.position ?? 1) === 1 && (
          <section
            aria-label={t("scenes:runQueue")}
            className={styles.runQueue}
          >
            <h3>{t("scenes:runQueue")}</h3>
            <ol>
              {queue.map((title, index) => (
                <li key={index} lang={project.writing_language}>
                  {title}
                </li>
              ))}
            </ol>
          </section>
        )}
      {active && (!compare || !writing) && (
        <>
          <p>
            {current.writing
              ? t("scenes:runProgress", current.writing)
              : t("scenes:runThinking")}
          </p>
          {current.writing?.text && (
            <article
              className={styles.liveText}
              lang={project.writing_language}
            >
              {current.writing.text}
            </article>
          )}
        </>
      )}
      {writesProse &&
        current.items.map(
          (item) =>
            typeof item.content.text === "string" && (
              <div className={styles.remarks} key={item.id}>
                <strong>{t("scenes:runRemarks")}</strong>
                <p lang={project.writing_language}>{item.content.text}</p>
              </div>
            ),
        )}
    </section>
  );
  const panel = (
    <section className={styles.runs} aria-label={t("scenes:runSection")}>
      <div className={styles.actions}>
        <PrimaryAction
          disabled={blocked || !approachesDraft.ready}
          onClick={(event) => {
            reviewOpener.current = event.currentTarget;
            setIntent("approaches");
          }}
        >
          {t("scenes:runAskApproaches")}
        </PrimaryAction>
        <QuietAction
          disabled={blocked || !directionDraft.ready}
          onClick={(event) => {
            reviewOpener.current = event.currentTarget;
            setIntent("direction");
          }}
        >
          {t("scenes:runAskDirection")}
        </QuietAction>
        {onCompare && (
          <QuietAction onClick={onCompare}>
            {t("scenes:runCompare")}
          </QuietAction>
        )}
      </div>
      <p>{t("scenes:runPreviewBeforeSending")}</p>
      {planDirty && <p>{t("scenes:runSavePlanFirst")}</p>}
      {failure && <Notice tone="warning">{failure}</Notice>}
      {receipt && !found && !review && (
        <Notice
          tone="warning"
          action={
            <QuietAction
              disabled={lookup.isFetching}
              onClick={() => void lookup.refetch()}
            >
              {t("scenes:runCheckAgain")}
            </QuietAction>
          }
        >
          {lookup.error?.message ??
            (lookup.isSuccess
              ? t("scenes:runReceiptMissing")
              : t("scenes:runOutcomeUnknown"))}
        </Notice>
      )}
      {history.error && (
        <ErrorState
          heading="h3"
          message={history.error.message}
          retry={() => void history.refetch()}
        />
      )}
      {compare && historyRows.length > 1 && (
        <Field
          label={t("scenes:runHistory")}
          control={(props) => (
            <select
              {...props}
              value={currentId ?? ""}
              onChange={(event) => {
                const id = event.currentTarget.value;
                setSelected(id);
                setSelectedApproach(
                  historyRows.find((entry) => entry.id === id)?.tool ===
                    "scene_approaches"
                    ? id
                    : undefined,
                );
              }}
            >
              {historyRows.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {sceneToolTitle(t, entry.tool)}
                  {" · "}
                  {new Intl.DateTimeFormat(i18n.language, {
                    dateStyle: "medium",
                    timeStyle: "short",
                  }).format(new Date(entry.created_at))}
                </option>
              ))}
            </select>
          )}
        />
      )}
      {compare && history.hasNextPage && (
        <QuietAction
          disabled={history.isFetchingNextPage}
          onClick={() => void history.fetchNextPage()}
        >
          {t("scenes:runOlder")}
        </QuietAction>
      )}
      {currentId && !current && progress.isPending && <LoadingState />}
      {progress.error && (
        <ErrorState
          heading="h3"
          message={progress.error.message}
          retry={() => void progress.refetch()}
        />
      )}
      {!showRunOutcome && runResult}
      {compare && approachRun && (
        <details open={!writing} className={styles.approachFold}>
          <summary>{t("scenes:runApproaches")}</summary>
          <ApproachChoices
            key={approachRun.id}
            sceneId={scene.id}
            run={approachRun}
            blocked={blocked}
            generate={(ids) =>
              openReview({ tool: "scene_write", approach_item_ids: ids })
            }
          />
        </details>
      )}
      {intent && (
        <Dialog
          open
          title={
            intent === "direction"
              ? t("scenes:runAskDirection")
              : t("scenes:runAskApproaches")
          }
          onOpenChange={(open) => {
            if (!open) setIntent(undefined);
          }}
          actions={
            <>
              <QuietAction onClick={() => setIntent(undefined)}>
                {t("patterns:cancel")}
              </QuietAction>
              <PrimaryAction
                disabled={
                  blocked ||
                  (intent === "direction" &&
                    (!instruction.trim() ||
                      Boolean(
                        target &&
                        (!/^\d+$/u.test(target) ||
                          Number(target) < 1 ||
                          Number(target) > 8000),
                      )))
                }
                onClick={() =>
                  openReview(
                    intent === "direction"
                      ? {
                          tool: "scene_write",
                          direction: instruction.trim(),
                          target_length: target ? Number(target) : null,
                        }
                      : {
                          tool: "scene_approaches",
                          author_note: instruction.trim() || null,
                        },
                  )
                }
              >
                {t("scenes:runPreview")}
              </PrimaryAction>
            </>
          }
        >
          <Field
            label={
              intent === "direction"
                ? t("scenes:runDirectionLabel")
                : t("scenes:runApproachNote")
            }
            control={(props) => (
              <textarea
                {...props}
                rows={4}
                maxLength={1000}
                value={instruction}
                onChange={(event) =>
                  inputDraft.change({ instruction: event.currentTarget.value })
                }
              />
            )}
          />
          {intent === "direction" && (
            <Field
              label={t("scenes:runTargetLength")}
              control={(props) => (
                <input
                  {...props}
                  type="number"
                  min={1}
                  max={8000}
                  value={target}
                  onChange={(event) =>
                    directionDraft.change({ target: event.currentTarget.value })
                  }
                />
              )}
            />
          )}
          {!inputDraft.stored && (
            <Notice tone="warning">{t("assist:storageFailed")}</Notice>
          )}
          {inputDraft.other && (
            <p>
              {t("assist:otherDraft")}{" "}
              <QuietAction onClick={inputDraft.recover}>
                {t("assist:recover")}
              </QuietAction>
            </p>
          )}
        </Dialog>
      )}
    </section>
  );
  const editDialogs = (
    <>
      {edit && !review && (
        <Dialog
          open
          wide
          scrollBody
          title={sceneToolTitle(t, edit.tool)}
          onOpenChange={(open) => {
            if (!open) onEditClose?.();
          }}
          actions={
            <>
              <QuietAction onClick={onEditClose}>
                {t("patterns:cancel")}
              </QuietAction>
              <PrimaryAction
                disabled={
                  blocked ||
                  editRefreshing ||
                  !editDraft.ready ||
                  (edit.tool === "scene_revise" && !editInstruction.trim())
                }
                onClick={() =>
                  openReview({
                    tool: edit.tool,
                    ...edit.reference,
                    instruction: editInstruction.trim() || null,
                  })
                }
              >
                {t("scenes:runPreview")}
              </PrimaryAction>
            </>
          }
        >
          <EditBaseText base={edit} />
          {recovered && (
            <Notice tone="info">{t("scenes:editEarlierRunFound")}</Notice>
          )}
          <Field
            label={
              edit.tool === "scene_revise"
                ? t("scenes:editInstruction")
                : t("scenes:continueInstruction")
            }
            control={(props) => (
              <textarea
                {...props}
                rows={4}
                maxLength={2000}
                value={editInstruction}
                onChange={(event) =>
                  editDraft.change({ instruction: event.currentTarget.value })
                }
              />
            )}
          />
          {busy && <Notice tone="warning">{t("scenes:editRunBusy")}</Notice>}
          {failure && (
            <Notice
              tone="warning"
              action={
                onEditRefresh && (
                  <QuietAction
                    disabled={editRefreshing}
                    onClick={onEditRefresh}
                  >
                    {t("scenes:editReloadBase")}
                  </QuietAction>
                )
              }
            >
              {failure}
            </Notice>
          )}
          {receipt && !found && (
            <Notice
              tone="warning"
              action={
                <QuietAction
                  disabled={lookup.isFetching}
                  onClick={() => void lookup.refetch()}
                >
                  {t("scenes:runCheckAgain")}
                </QuietAction>
              }
            >
              {lookup.error?.message ??
                (lookup.isSuccess
                  ? t("scenes:runReceiptMissing")
                  : t("scenes:runOutcomeUnknown"))}
            </Notice>
          )}
          {history.error && (
            <ErrorState
              heading="h3"
              message={history.error.message}
              retry={() => void history.refetch()}
            />
          )}
          {!editDraft.stored && (
            <Notice tone="warning">{t("assist:storageFailed")}</Notice>
          )}
          {editDraft.other && (
            <p>
              {t("assist:otherDraft")}{" "}
              <QuietAction onClick={editDraft.recover}>
                {t("assist:recover")}
              </QuietAction>
            </p>
          )}
        </Dialog>
      )}
      {review && (
        <SceneRunPreview
          sceneId={scene.id}
          revision={scene.revision}
          request={review.request}
          base={isSceneEdit(review.request.tool) ? edit : undefined}
          refreshBase={
            onEditRefresh &&
            (() => {
              setReview(undefined);
              setBudgetQuestion(undefined);
              onEditRefresh();
            })
          }
          submitting={submitting}
          budgetQuestion={budgetQuestion}
          restoreFocus={() => reviewOpener.current}
          close={() => {
            setReview(undefined);
            setBudgetQuestion(undefined);
          }}
          submit={(request, digest, confirmation) =>
            void submit(request, digest, confirmation)
          }
        />
      )}
    </>
  );
  const showDetails =
    detailsOpen ??
    (!hasVersions ||
      active ||
      current?.tool === "scene_approaches" ||
      (current === undefined && newestKnown?.tool === "scene_approaches") ||
      Boolean(selectedApproach));
  if (editOnly)
    return (
      <>
        {!edit && (recovered || active) && (
          <Notice
            tone="info"
            action={
              <QuietAction onClick={onEditAccepted}>
                {t("scenes:runCompare")}
              </QuietAction>
            }
          >
            {recovered
              ? t("scenes:editEarlierRunFound")
              : t("scenes:editRunBusy")}
          </Notice>
        )}
        {editDialogs}
      </>
    );
  return compare ? (
    <>
      {editDialogs}
      {showRunOutcome && runResult}
      <details open={showDetails} className={styles.runDetails}>
        <summary
          onClick={(event) => {
            event.preventDefault();
            setDetailsOpen(!showDetails);
          }}
        >
          {t("scenes:runDetails")}
        </summary>
        {panel}
      </details>
    </>
  ) : (
    <>
      {panel}
      {editDialogs}
    </>
  );
}

function budgetDetails(
  params: Record<string, unknown>,
): BudgetQuestion | undefined {
  const {
    confirmation,
    known_cost_usd,
    unknown_cost_calls,
    unsettled_calls,
    budget_usd,
    new_budget_usd,
  } = params;
  if (
    typeof confirmation === "string" &&
    typeof known_cost_usd === "string" &&
    typeof unknown_cost_calls === "number" &&
    typeof budget_usd === "string" &&
    (new_budget_usd === null || typeof new_budget_usd === "string")
  )
    return {
      token: confirmation,
      known: known_cost_usd,
      unknown: unknown_cost_calls,
      unsettled: typeof unsettled_calls === "number" ? unsettled_calls : 0,
      limit: budget_usd,
      next: new_budget_usd,
    };
}

function newReceiptId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6]! & 15) | 64;
  bytes[8] = (bytes[8]! & 63) | 128;
  const hex = Array.from(bytes, (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  return [
    hex.slice(0, 8),
    hex.slice(8, 12),
    hex.slice(12, 16),
    hex.slice(16, 20),
    hex.slice(20),
  ].join("-");
}

function ApproachChoices({
  sceneId,
  run,
  blocked,
  generate,
}: {
  sceneId: string;
  run: SceneRun;
  blocked: boolean;
  generate: (ids: string[]) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const options = run.items.filter((item) => item.kind === "option");
  const [unchecked, setUnchecked] = useState<string[]>([]);
  const selected = options.filter((item) => !unchecked.includes(item.id));
  const ids = selected.map((item) => item.id);
  const estimate = useQuery({
    queryKey: [
      ...sceneKeys.runs(project.id, sceneId),
      "selected-estimate",
      ...ids,
    ],
    enabled: !blocked && ids.length > 0,
    queryFn: ({ signal }) =>
      previewSceneRun(
        api,
        project.id,
        sceneId,
        {
          tool: "scene_write",
          approach_item_ids: ids,
        },
        signal,
      ),
  });
  const size = estimate.data?.sizes.find(
    (entry) => entry.context_size === estimate.data?.selected_size,
  );
  if (!options.length) return null;
  return (
    <fieldset>
      <legend>{t("scenes:runApproaches")}</legend>
      <p>
        {run.cost_usd === null ? (
          <SceneRunCost {...run} />
        ) : (
          t("scenes:runFastPaid", { amount: run.cost_usd })
        )}
      </p>
      <div className={styles.approaches}>
        {options.map(({ id, content }) => (
          <label key={id} className={styles.approach}>
            <input
              type="checkbox"
              checked={!unchecked.includes(id)}
              onChange={(event) =>
                setUnchecked(
                  event.currentTarget.checked
                    ? unchecked.filter((entry) => entry !== id)
                    : [...unchecked, id],
                )
              }
            />
            <span className={styles.approachTitle}>
              <strong>
                {typeof content.title === "string" && content.title}
              </strong>
              {content.flavour === "surprise" && (
                <span>✦ {t("scenes:runSurprise")}</span>
              )}
            </span>
            <dl>
              {(
                [
                  ["opens_on", t("scenes:runOpens")],
                  ["carried_by", t("scenes:runCarriedBy")],
                  ["ends_on", t("scenes:runEnds")],
                  ["leaves_out", t("scenes:runLeavesOut")],
                  ["risk", t("scenes:runRisk")],
                ] as const
              ).map(([key, label]) => (
                <div key={key}>
                  <dt>{label}</dt>
                  <dd>
                    {typeof content[key] === "string" ? content[key] : ""}
                  </dd>
                </div>
              ))}
            </dl>
          </label>
        ))}
      </div>
      <div className={styles.approachFoot}>
        <div>
          {t("scenes:runSelectedCalls", { count: ids.length })}
          {size ? (
            <Estimate size={size} />
          ) : (
            <p>{t("scenes:runEstimateUnknown")}</p>
          )}
        </div>
        <PrimaryAction
          disabled={blocked || !ids.length}
          onClick={() => generate(ids)}
        >
          {t("scenes:runWriteSelected", { count: ids.length })}
        </PrimaryAction>
      </div>
    </fieldset>
  );
}
