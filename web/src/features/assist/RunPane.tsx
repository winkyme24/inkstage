import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { RenderBoundary } from "../../shell/RenderBoundary";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { UnsettledCalls } from "../../shared/UnsettledCalls";
import { isActiveRun } from "../../shared/useRunPoller";
import { useApi } from "../../shell/api-context";
import type { TreeNode } from "../outline/outline-data";
import type { OutlineSelection } from "../outline/selection";
import { runKeys } from "./keys";
import { type Run, type RunEntry, runPath, useRun } from "./queries";
import { RunResults } from "./RunResults";
import { anchorTitles, selectionFromRun } from "./selectionContext";
import styles from "./Help.module.css";

export function RunCost({ run }: { run: Run | RunEntry }) {
  const { t } = useTranslation();
  if (!("unknown_cost_calls" in run)) return <>{t("assist:costPending")}</>;
  const { unsettled_calls: pending } = run;
  if (
    run.unknown_cost_calls === 0 &&
    /^0(?:\.0+)?$/u.test(run.known_cost_usd)
  ) {
    if (pending > 0) return <UnsettledCalls count={pending} />;
    if (isActiveRun(run)) return <>{t("assist:costPending")}</>;
  }
  return (
    <>
      {run.unknown_cost_calls > 0
        ? /^0(?:\.0+)?$/u.test(run.known_cost_usd)
          ? t("assist:allUnknownCost", { count: run.unknown_cost_calls })
          : t("assist:unknownCost", {
              amount: run.known_cost_usd,
              count: run.unknown_cost_calls,
            })
        : t("assist:knownCost", { amount: run.known_cost_usd })}
      {pending > 0 && (
        <>
          {" · "}
          <UnsettledCalls count={pending} />
        </>
      )}
    </>
  );
}

export function RunStatus({ run }: { run: Pick<Run, "partial" | "status"> }) {
  const { t } = useTranslation();
  return (
    <>
      {run.status === "succeeded" && run.partial
        ? t("assist:partial")
        : t(`common:codes.RunStatus.${run.status}`)}
    </>
  );
}

export function RunPane({
  projectId,
  runId,
  index,
  language,
  back,
  outline,
  start,
  selectNode,
  openAdoption,
  adoptions,
}: {
  projectId: string;
  runId: string;
  index: ReadonlyMap<string, TreeNode>;
  language: string;
  back: () => void;
  outline: () => void;
  start: (run: Run, anchor: OutlineSelection) => void;
  selectNode: (id: string) => void;
  openAdoption: (id: string) => void;
  adoptions: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const progress = useRun(projectId, runId);
  const run = progress.data;
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState("");
  const pending = useRef(false);
  const active = isActiveRun(run);
  const path = runPath(projectId, runId);

  function refresh() {
    return cache.invalidateQueries({ queryKey: runKeys.all(projectId) });
  }

  async function cancel() {
    if (pending.current) return;
    pending.current = true;
    setCancelling(true);
    setCancelError("");
    try {
      const { data } = await api.POST(
        "/api/projects/{project_id}/assist/runs/{run_id}/cancel",
        { params: { path } },
      );
      if (data?.id !== runId)
        throw new ApiError(200, "unexpected", t("errors:writeOutcomeUnknown"));
      cache.setQueryData<Run>(runKeys.detail(projectId, runId), (previous) => ({
        ...previous,
        ...data,
      }));
    } catch (failure) {
      if (!(failure instanceof DOMException && failure.name === "AbortError")) {
        setCancelError(
          failure instanceof ApiError
            ? failure.message
            : t("errors:writeOutcomeUnknown"),
        );
      }
    } finally {
      await refresh();
      setCancelling(false);
      pending.current = false;
    }
  }

  const selection = run ? selectionFromRun(run.anchor) : undefined;
  const anchorText =
    selection && selection.kind !== "outline"
      ? anchorTitles(selection, index)
          .map((title) => title ?? t("assist:anchorMissing"))
          .join(" → ") || t("assist:anchorMissing")
      : t("assist:wholeOutline");
  const authorText = [
    run?.input.text,
    run?.input.question,
    run?.input.need,
    run?.input.purpose,
    run?.input.note,
  ].filter(
    (value): value is string => typeof value === "string" && !!value.trim(),
  );
  const findingRun = run?.tool === "stress_test";
  return (
    <section
      className={styles.surface}
      data-run="true"
      aria-labelledby="assist-heading"
    >
      <header className={styles.header}>
        <div className={styles.links}>
          <h1 id="assist-heading" tabIndex={-1}>
            {run ? t(`common:codes.ToolCode.${run.tool}`) : t("assist:help")}
          </h1>
          {run && !findingRun && (
            <span className={styles.metadata} lang={language}>
              {anchorText}
            </span>
          )}
        </div>
        <div className={styles.links}>
          {run && (
            <div className={styles.metadata} role="status">
              <span>
                <RunStatus run={run} />
              </span>
              <span>
                <RunCost run={run} />
              </span>
            </div>
          )}
          <button type="button" className={styles.quiet} onClick={adoptions}>
            {t("assist:adoptionHistory")}
          </button>
          <button type="button" className={styles.quiet} onClick={back}>
            {t("assist:history")}
          </button>
          {!active && (
            <button type="button" className={styles.quiet} onClick={outline}>
              {t("assist:backOutline")}
            </button>
          )}
        </div>
      </header>
      {progress.isPending && <LoadingState />}
      {progress.error && (
        <ErrorState
          message={progress.error.message}
          retry={
            progress.error instanceof ApiError && progress.error.status === 404
              ? undefined
              : () => void progress.refetch()
          }
        />
      )}
      {run && (
        <>
          {authorText.length > 0 && (
            <blockquote className={styles.question} lang={language}>
              {authorText.map((line, index) => (
                <p key={index}>
                  <q>{line}</q>
                </p>
              ))}
            </blockquote>
          )}
          {active && (
            <>
              <Notice>
                <span aria-hidden="true">◷ </span>
                {run.step === "generate"
                  ? t("assist:generating")
                  : t("assist:working")}
                {" · "}
                {t("assist:keepEditing")}
              </Notice>
              <div className={styles.links}>
                <button
                  type="button"
                  className={styles.quiet}
                  onClick={outline}
                >
                  {t("assist:backOutline")}
                </button>
                <button
                  type="button"
                  className={styles.quiet}
                  disabled={cancelling}
                  onClick={() => void cancel()}
                >
                  {t("assist:cancelRun")}
                </button>
              </div>
            </>
          )}
          {run.status === "failed" && (
            <Notice tone="warning">
              {run.error_message || t("assist:failed")}
            </Notice>
          )}
          {run.status === "interrupted" && (
            <Notice tone="warning">{t("assist:interrupted")}</Notice>
          )}
          {run.status === "succeeded" && run.partial && (
            <Notice tone="warning">{t("assist:partialHelp")}</Notice>
          )}
          {cancelError && <Notice tone="warning">{cancelError}</Notice>}
          {"items" in run && (
            <RenderBoundary
              fallback={
                <Notice tone="warning">{t("assist:unreadableResult")}</Notice>
              }
            >
              <RunResults
                run={run}
                items={run.items}
                projectId={projectId}
                index={index}
                language={language}
                selectNode={selectNode}
                openAdoption={openAdoption}
                anchorText={anchorText}
                startAgain={selection ? () => start(run, selection) : undefined}
              />
            </RenderBoundary>
          )}
          {!active && selection && (
            <div className={styles.actions}>
              <button
                type="button"
                className={styles.quiet}
                onClick={() => start(run, selection)}
              >
                {t("assist:startAgain")}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}

export function EraseRunDialog({
  projectId,
  runId,
  close,
}: {
  projectId: string;
  runId: string;
  close: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [error, setError] = useState("");

  async function erase() {
    setError("");
    try {
      const response = await api.DELETE(
        "/api/projects/{project_id}/assist/runs/{run_id}",
        {
          params: { path: runPath(projectId, runId) },
        },
      );
      if (response.response.status !== 204)
        throw new ApiError(
          response.response.status,
          "unexpected",
          t("errors:writeOutcomeUnknown"),
        );
      cache.removeQueries({
        queryKey: runKeys.detail(projectId, runId),
        exact: true,
      });
      close();
    } catch (failure) {
      if (!(failure instanceof DOMException && failure.name === "AbortError"))
        setError(
          failure instanceof ApiError
            ? failure.message
            : t("errors:writeOutcomeUnknown"),
        );
      return false as const;
    } finally {
      void cache.invalidateQueries({ queryKey: runKeys.all(projectId) });
    }
  }

  return (
    <ConfirmDialog
      open
      destructive
      title={t("assist:erase")}
      confirmLabel={t("assist:erase")}
      onConfirm={erase}
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <Notice tone="warning">{t("assist:eraseHelp")}</Notice>
      {error && <Notice tone="warning">{error}</Notice>}
    </ConfirmDialog>
  );
}
