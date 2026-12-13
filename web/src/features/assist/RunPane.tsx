import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { isActiveRun } from "../../shared/useRunPoller";
import { useApi } from "../../shell/api-context";
import type { TreeNode } from "../outline/outline-data";
import type { OutlineSelection } from "../outline/selection";
import { runKeys } from "./keys";
import { type Run, type RunEntry, runPath, useRun } from "./queries";
import { RunResults } from "./RunResults";
import { selectionFromRun } from "./selectionContext";
import styles from "./Help.module.css";

export function RunCost({ run }: { run: Run | RunEntry }) {
  const { t } = useTranslation();
  if (!("unknown_cost_calls" in run)) return <>{t("assist:costPending")}</>;
  return (
    <>
      {run.unknown_cost_calls > 0
        ? t("assist:unknownCost", {
            amount: run.known_cost_usd,
            count: run.unknown_cost_calls,
          })
        : t("assist:knownCost", { amount: run.known_cost_usd })}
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
  start: (tool: string, anchor: OutlineSelection) => void;
  selectNode: (id: string) => void;
  openAdoption: (id: string) => void;
  adoptions: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const progress = useRun(projectId, runId);
  const run = progress.data;
  const [erasing, setErasing] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState("");
  const [eraseError, setEraseError] = useState("");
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

  async function erase() {
    setEraseError("");
    try {
      const response = await api.DELETE(
        "/api/projects/{project_id}/assist/runs/{run_id}",
        { params: { path } },
      );
      if (response.response.status !== 204)
        throw new ApiError(
          response.response.status,
          "unexpected",
          t("errors:writeOutcomeUnknown"),
        );
      back();
      cache.removeQueries({
        queryKey: runKeys.detail(projectId, runId),
        exact: true,
      });
      return;
    } catch (failure) {
      if (!(failure instanceof DOMException && failure.name === "AbortError")) {
        setEraseError(
          failure instanceof ApiError
            ? failure.message
            : t("errors:writeOutcomeUnknown"),
        );
      }
      return false as const;
    } finally {
      void refresh();
    }
  }

  const selection = run ? selectionFromRun(run.anchor) : undefined;
  const anchorText =
    selection?.kind === "node"
      ? (index.get(selection.nodeId)?.title ?? t("assist:anchorMissing"))
      : selection?.kind === "span"
        ? [selection.afterId, selection.beforeId]
            .flatMap((id) =>
              id ? [index.get(id)?.title ?? t("assist:anchorMissing")] : [],
            )
            .join(" · ")
        : t("assist:wholeOutline");
  return (
    <section className={styles.surface} aria-labelledby="assist-heading">
      <header className={styles.header}>
        <h1 id="assist-heading" tabIndex={-1}>
          {run ? t(`common:codes.ToolCode.${run.tool}`) : t("assist:help")}
        </h1>
        <div className={styles.links}>
          <button type="button" className={styles.quiet} onClick={adoptions}>
            {t("assist:adoptionHistory")}
          </button>
          <button type="button" className={styles.quiet} onClick={back}>
            {t("assist:history")}
          </button>
          <button type="button" className={styles.quiet} onClick={outline}>
            {t("assist:backOutline")}
          </button>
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
          <div className={styles.header}>
            <div className={styles.metadata} role="status">
              <span>
                <RunStatus run={run} />
              </span>
              {anchorText && <span lang={language}>{anchorText}</span>}
              {run.step && active && (
                <span>
                  {run.step === "generate"
                    ? t("assist:generating")
                    : t("assist:working")}
                </span>
              )}
            </div>
            <span className={styles.metadata}>
              <RunCost run={run} />
            </span>
          </div>
          {typeof run.input.question === "string" && (
            <p className={styles.question} lang={language}>
              {run.input.question}
            </p>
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
            <RunResults
              run={run}
              items={run.items}
              projectId={projectId}
              index={index}
              language={language}
              selectNode={selectNode}
              openAdoption={openAdoption}
            />
          )}
          <div className={styles.actions}>
            {!active && selection && (
              <button
                type="button"
                className={styles.quiet}
                onClick={() => start(run.tool, selection)}
              >
                {t("assist:startAgain")}
              </button>
            )}
            {active && (
              <button
                type="button"
                disabled={cancelling}
                onClick={() => void cancel()}
              >
                {t("assist:cancelRun")}
              </button>
            )}
            <button
              type="button"
              className={styles.quiet}
              disabled={cancelling}
              onClick={() => setErasing(true)}
            >
              {t("assist:erase")}
            </button>
          </div>
        </>
      )}
      {erasing && (
        <ConfirmDialog
          open
          destructive
          title={t("assist:erase")}
          description={t("assist:eraseHelp")}
          confirmLabel={t("assist:erase")}
          onConfirm={erase}
          onOpenChange={(open) => {
            if (!open) setErasing(false);
          }}
        >
          {eraseError && <Notice tone="warning">{eraseError}</Notice>}
        </ConfirmDialog>
      )}
    </section>
  );
}
