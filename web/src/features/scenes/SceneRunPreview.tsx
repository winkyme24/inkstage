import { useQueries, useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Dialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { sceneKeys } from "./keys";
import { previewSceneRun } from "./run-data";
import type { SceneRunRequest, SendScope, SendSize } from "./run-data";
import { loadOutline, loadScenes } from "./scene-data";
import styles from "./SceneRuns.module.css";

export function SceneRunCost({
  cost_usd,
  known_cost_usd,
  unknown_cost_calls,
}: {
  cost_usd?: string | null;
  known_cost_usd?: string | null;
  unknown_cost_calls?: number | null;
}) {
  const { t } = useTranslation();
  if (unknown_cost_calls && known_cost_usd != null)
    return t("scenes:runCostLowerBound", {
      amount: known_cost_usd,
      count: unknown_cost_calls,
    });
  return cost_usd == null
    ? t("scenes:runCostUnknown")
    : t("scenes:runCost", { amount: cost_usd });
}

function Estimate({ size }: { size: SendSize }) {
  const { t } = useTranslation();
  return size.estimate ? (
    <p>
      {t("scenes:runEstimate", {
        low: size.estimate.low_usd,
        high: size.estimate.high_usd,
        count: size.estimate.measured_calls,
      })}{" "}
      {size.estimate.source === "outline_runs" &&
        t("scenes:runEstimateFromOutline")}
    </p>
  ) : (
    <p>{t("scenes:runEstimateUnknown")}</p>
  );
}

export function SceneRunPreview({
  sceneId,
  revision,
  request,
  submitting,
  budgetQuestion,
  close,
  submit,
}: {
  sceneId: string;
  revision: number;
  request: SceneRunRequest;
  submitting: boolean;
  budgetQuestion?: { token: string; message: string };
  close: () => void;
  submit: (
    request: SceneRunRequest,
    digest: string,
    confirmation?: string,
  ) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const [size, setSize] = useState<SendScope>();
  const [previewWide, setPreviewWide] = useState(false);
  const instance = useId();
  const query = useQuery({
    queryKey: [
      ...sceneKeys.preview(project.id, sceneId, revision),
      instance,
      previewWide,
    ],
    queryFn: ({ signal }) =>
      previewSceneRun(
        api,
        project.id,
        sceneId,
        previewWide ? { ...request, context_size: "wide" } : request,
        signal,
      ),
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const preview = query.data;
  const cuts = preview?.sizes.flatMap((entry) => entry.cut_details) ?? [];
  const sceneCuts = cuts.some(
    ({ kind, ids }) =>
      Boolean(ids?.length) &&
      ["earlier_text", "picked_text", "next_text", "reveal_lines"].includes(
        kind,
      ),
  );
  const outlineCuts = cuts.some(
    ({ kind, ids }) =>
      Boolean(ids?.length) && (kind === "outline" || kind === "surroundings"),
  );
  const scenes = useQuery({
    queryKey: sceneKeys.list(project.id),
    queryFn: ({ signal }) => loadScenes(api, project.id, signal),
    enabled: sceneCuts,
  });
  const outline = useQuery({
    queryKey: sceneKeys.outline(project.id),
    queryFn: ({ signal }) => loadOutline(api, project.id, signal),
    enabled: outlineCuts,
  });
  const cardIds = [
    ...new Set(
      cuts.flatMap(({ kind, ids }) => (kind === "cast" ? (ids ?? []) : [])),
    ),
  ];
  const cards = useQueries({
    queries: cardIds.map((id) => ({
      queryKey: sceneKeys.card(project.id, id),
      queryFn: async ({ signal }: { signal: AbortSignal }) =>
        (
          await api.GET("/api/projects/{project_id}/entities/{entity_id}", {
            params: { path: { project_id: project.id, entity_id: id } },
            signal,
          })
        ).data,
    })),
  });
  const names = new Map([
    ...(scenes.data ?? []).map(({ id, title }) => [id, title] as const),
    ...(outline.data ?? []).map(({ id, title }) => [id, title] as const),
    ...cards.flatMap(({ data }) =>
      data ? [[data.id, data.name] as const] : [],
    ),
  ]);
  const selected = preview?.sizes.find(
    (entry) => entry.context_size === (size ?? preview.selected_size),
  );
  const name = (context: SendScope) =>
    context === "wide" ? t("scenes:runWide") : t("scenes:runStandard");
  const blocks = [
    t("scenes:runBlock.0"),
    t("scenes:runBlock.1"),
    t("scenes:runBlock.2"),
    t("scenes:runBlock.3"),
    t("scenes:runBlock.4"),
    t("scenes:runBlock.5"),
    t("scenes:runBlock.6"),
    t("scenes:runBlock.7"),
    t("scenes:runBlock.8"),
    t("scenes:runBlock.9"),
  ];
  const calls = {
    count: preview?.calls ?? 0,
    cap: preview?.output_cap_tokens ?? 0,
  };
  return (
    <Dialog
      open
      wide
      busy={submitting}
      title={
        budgetQuestion ? t("scenes:runBudgetQuestion") : t("scenes:runPreview")
      }
      onOpenChange={(open) => {
        if (!open) close();
      }}
      actions={
        <>
          <QuietAction disabled={submitting} onClick={close}>
            {t("patterns:cancel")}
          </QuietAction>
          <PrimaryAction
            disabled={submitting || query.isError || !selected?.available}
            onClick={() => {
              if (selected)
                submit(
                  { ...request, context_size: selected.context_size },
                  selected.context_digest,
                  budgetQuestion?.token,
                );
            }}
          >
            {budgetQuestion
              ? t("scenes:runBudgetConfirm")
              : t("scenes:runSend")}
          </PrimaryAction>
        </>
      }
    >
      {budgetQuestion && (
        <Notice tone="warning">{budgetQuestion.message}</Notice>
      )}
      {query.error ? (
        <ErrorState
          heading="h3"
          message={query.error.message}
          retry={() => void query.refetch()}
        >
          {!previewWide &&
            query.error instanceof ApiError &&
            query.error.code === "scenes.context_too_large" &&
            query.error.params.selected_size === "standard" && (
              <QuietAction onClick={() => setPreviewWide(true)}>
                {t("scenes:runTryWide")}
              </QuietAction>
            )}
        </ErrorState>
      ) : !preview || !selected ? (
        <LoadingState />
      ) : (
        <>
          <p>{t("scenes:runLeavesComputer")}</p>
          <p>
            {request.tool === "scene_approaches"
              ? t("scenes:runFastCalls", calls)
              : t("scenes:runStrongCalls", calls)}
          </p>
          <p>
            {t("scenes:runBudgetAmounts", {
              budget: preview.budget_usd,
              amount: preview.known_cost_usd,
              count: preview.unknown_cost_calls,
            })}
          </p>
          {preview.budget_unreliable && (
            <Notice tone="warning">{t("scenes:runBudgetUnreliable")}</Notice>
          )}
          {preview.price_unavailable && (
            <Notice tone="warning">{t("scenes:runNoPrice")}</Notice>
          )}
          <fieldset disabled={submitting || Boolean(budgetQuestion)}>
            <legend>{t("scenes:runContextSize")}</legend>
            {preview.sizes.map((entry) => (
              <label key={entry.context_size} className={styles.sizeChoice}>
                <input
                  type="radio"
                  name="scene-context-size"
                  checked={selected.context_size === entry.context_size}
                  onChange={() => setSize(entry.context_size)}
                />
                {t("scenes:runSizeChoice", {
                  name: name(entry.context_size),
                  count: entry.common_characters,
                })}
              </label>
            ))}
          </fieldset>
          {preview.sizes.map((entry) => (
            <section key={entry.context_size}>
              <h3>{name(entry.context_size)}</h3>
              <Estimate size={entry} />
              {!entry.available && (
                <Notice tone="warning">{t("scenes:runTooLarge")}</Notice>
              )}
              <details open={entry.context_size === selected.context_size}>
                <summary>{t("scenes:runMaterials")}</summary>
                <dl className={styles.materials}>
                  {entry.common_blocks.map((block) => (
                    <div key={block.block}>
                      <dt>{blocks[block.block]}</dt>
                      <dd>
                        {t("scenes:chosenLength", { count: block.characters })}
                      </dd>
                    </div>
                  ))}
                </dl>
                {entry.per_call_characters.map((count, index) => (
                  <p key={index}>
                    {t("scenes:runCallMaterial", { count, index: index + 1 })}
                  </p>
                ))}
                {entry.pov_shortened && <p>{t("scenes:runPovShortened")}</p>}
                {entry.cut_details.length > 0 ? (
                  <ul>
                    {entry.cut_details.map((cut, index) => {
                      const titles = (cut.ids ?? []).flatMap(
                        (id) => names.get(id) ?? [],
                      );
                      return (
                        <li key={index}>
                          {t(`common:codes.ContextCutKind.${cut.kind}`)}
                          {" · "}
                          {t("scenes:runCutCounts", {
                            omitted: cut.omitted ?? 0,
                            shortened: cut.shortened ?? 0,
                          })}
                          {titles.length > 0 && (
                            <p lang={project.writing_language}>
                              {titles.join(t("scenes:versionSeparator"))}
                            </p>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p>{t("scenes:runNoCuts")}</p>
                )}
              </details>
            </section>
          ))}
          {preview.includes_earlier_reveals && (
            <p>{t("scenes:runEarlierReveals")}</p>
          )}
          {request.direction && (
            <p>
              {t("scenes:runDirectionLabel")} {request.direction}
            </p>
          )}
          {request.author_note && (
            <p>
              {t("scenes:runApproachNote")} {request.author_note}
            </p>
          )}
        </>
      )}
    </Dialog>
  );
}
