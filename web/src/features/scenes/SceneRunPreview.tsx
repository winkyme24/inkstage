import { useQueries, useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Dialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { UnsettledCalls } from "../../shared/UnsettledCalls";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { proseLimit } from "./draft-data";
import { sceneKeys } from "./keys";
import { previewSceneRun } from "./run-data";
import type {
  SceneEditBase,
  SceneRunRequest,
  SendScope,
  SendSize,
} from "./run-data";
import { loadOutline, loadScenes } from "./scene-data";
import styles from "./SceneRuns.module.css";

export type BudgetQuestion = {
  token: string;
  known: string;
  unknown: number;
  unsettled: number;
  limit: string;
  next: string | null;
};

export function RunProgress({
  label,
  active,
}: {
  label: string;
  active?: boolean;
}) {
  return (
    <span role="status">
      {active && <span className={styles.runClock} aria-hidden="true" />}
      {label}
    </span>
  );
}

const cutBlocks = {
  style_notes: 2,
  style_samples: 2,
  outline: 3,
  cast: 4,
  earlier_text: 5,
  picked_text: 5,
  surroundings: 6,
  next_text: 7,
  reveal_lines: 8,
} as const;

export function SceneRunCost({
  cost_usd,
  known_cost_usd,
  unknown_cost_calls,
  unsettled_calls = 0,
  active,
  amount,
  total = false,
}: {
  cost_usd?: string | null;
  known_cost_usd?: string | null;
  unknown_cost_calls?: number | null;
  unsettled_calls?: number | null;
  active?: boolean;
  amount?: components["schemas"]["Amount"] | null;
  total?: boolean;
}) {
  const { t } = useTranslation();
  const pending = unsettled_calls ?? 0;
  if (amount)
    return t("review:payerAmount", { amount: amount.value, unit: amount.unit });
  if (total && known_cost_usd != null)
    return (
      <>
        {t("scenes:runCostLowerBound", {
          amount: known_cost_usd,
          count: unknown_cost_calls ?? 0,
        })}
        {pending > 0 && (
          <>
            {" "}
            · <UnsettledCalls count={pending} />
          </>
        )}
      </>
    );
  if (active || pending > 0)
    return (
      <>
        {t("scenes:runCostSoFar", {
          amount:
            known_cost_usd && known_cost_usd !== "0"
              ? t("scenes:runBudgetDollars", { amount: known_cost_usd })
              : t("scenes:runNoKnownSpend"),
        })}
        {(unknown_cost_calls ?? 0) > 0 && (
          <>
            {" · "}
            {t("scenes:runCostUnknownCount", { count: unknown_cost_calls })}
          </>
        )}
        {pending > 0 && (
          <>
            {" · "}
            <UnsettledCalls count={pending} />
          </>
        )}
      </>
    );
  if (unknown_cost_calls && known_cost_usd != null)
    return t("scenes:runCostLowerBound", {
      amount: known_cost_usd,
      count: unknown_cost_calls,
    });
  return cost_usd == null
    ? t("scenes:runCostUnknown")
    : t("scenes:runCost", { amount: cost_usd });
}

export function Estimate({
  size,
  quote,
}: {
  size?: SendSize;
  quote?: components["schemas"]["Quote"];
}) {
  const { t } = useTranslation();
  if (quote) {
    const { low, high, ceiling, unit } = quote;
    return (
      <dl className={styles.quote}>
        <div>
          <dt>{t("review:usualCost")}</dt>
          <dd>
            {low !== null && high !== null
              ? t("review:estimateRange", { low, high, unit })
              : t("review:estimateUnknown")}
          </dd>
        </div>
        <div>
          <dt>{t("review:maximumCost")}</dt>
          <dd>
            {ceiling !== null
              ? t("review:payerAmount", { amount: ceiling, unit })
              : t("review:estimateUnknown")}
          </dd>
        </div>
      </dl>
    );
  }
  return size?.estimate ? (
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

export function EditBaseText({ base }: { base: SceneEditBase }) {
  const { t } = useTranslation();
  const project = useProject();
  const title = t("scenes:editBase", { title: base.title });
  return (
    <section className={styles.editBase}>
      <h3>{title}</h3>
      <div
        role="region"
        aria-label={title}
        tabIndex={0}
        lang={project.writing_language}
      >
        {base.text}
      </div>
    </section>
  );
}

export function useSceneCutNames(cuts: components["schemas"]["ContextCut"][]) {
  const api = useApi();
  const project = useProject();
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
  return names;
}

export function SceneRunPreview({
  sceneId,
  revision,
  request,
  base,
  refreshBase,
  submitting,
  budgetQuestion,
  close,
  restoreFocus,
  submit,
}: {
  sceneId: string;
  revision: number;
  request: SceneRunRequest;
  base?: SceneEditBase;
  refreshBase?: () => void;
  submitting: boolean;
  budgetQuestion?: BudgetQuestion;
  close: () => void;
  restoreFocus: () => HTMLElement | null;
  submit: (
    request: SceneRunRequest,
    digest: string,
    confirmation?: string,
  ) => void;
}) {
  const { t, i18n } = useTranslation();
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
  const names = useSceneCutNames(cuts);
  const selected = preview?.sizes.find(
    (entry) => entry.context_size === (size ?? preview.selected_size),
  );
  const standard = preview?.sizes.find(
    ({ context_size }) => context_size === "standard",
  );
  const wide = preview?.sizes.find(
    ({ context_size }) => context_size === "wide",
  );
  const name = (context: SendScope) =>
    context === "wide" ? t("scenes:runWide") : t("scenes:runStandard");
  const alternate = selected?.context_size === "wide" ? standard : wide;
  const selectedCuts =
    selected?.cut_details.filter(
      ({ omitted, shortened }) => omitted || shortened,
    ) ?? [];
  const cut =
    selectedCuts.find(({ kind }) => kind === "earlier_text") ?? selectedCuts[0];
  const list = new Intl.ListFormat(i18n.language, { style: "short" });
  const cutSummary = cut
    ? t("scenes:runContextCut", {
        scope: t(`common:codes.ContextCutKind.${cut.kind}`),
        title: list.format(
          (cut.ids ?? []).flatMap((id) => {
            const title = names.get(id);
            return title ? [t("scenes:runContextCutTitle", { title })] : [];
          }),
        ),
        changes: list.format([
          ...(cut.shortened
            ? [t("scenes:runContextShortened", { count: cut.shortened })]
            : []),
          ...(cut.omitted
            ? [t("scenes:runContextOmitted", { count: cut.omitted })]
            : []),
        ]),
      })
    : t("scenes:runNoCuts");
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
  const noRoom =
    query.error instanceof ApiError &&
    (query.error.code === "scenes.revise_no_room" ||
      query.error.code === "scenes.continuation_no_room")
      ? query.error
      : undefined;
  const editTitle =
    base &&
    (request.tool === "scene_revise"
      ? t("scenes:revisePreviewTitle", { title: base.title })
      : t("scenes:continuePreviewTitle", { title: base.title }));
  const numbers = new Intl.NumberFormat(i18n.language);
  function send(confirmation?: string) {
    if (selected)
      submit(
        { ...request, context_size: selected.context_size },
        selected.context_digest,
        confirmation,
      );
  }
  if (budgetQuestion && selected) {
    return (
      <Dialog
        open
        scrollBody
        busy={submitting}
        title={t("scenes:runBudgetQuestion")}
        onOpenChange={(open) => {
          if (!open) close();
        }}
        actions={
          <>
            {budgetQuestion.next !== null && (
              <p className={styles.budgetRule}>{t("scenes:runBudgetRule")}</p>
            )}
            <QuietAction disabled={submitting} onClick={close}>
              {t("patterns:cancel")}
            </QuietAction>
            <PrimaryAction
              disabled={submitting}
              onClick={() => send(budgetQuestion.token)}
            >
              {budgetQuestion.next === null
                ? t("scenes:runBudgetConfirm")
                : t("scenes:runBudgetRaiseAndStart", {
                    amount: budgetQuestion.next,
                  })}
            </PrimaryAction>
          </>
        }
      >
        <dl className={styles.budgetAmounts}>
          <div>
            <dt>{t("scenes:runBudgetKnown")}</dt>
            <dd>
              {t("scenes:runBudgetDollars", { amount: budgetQuestion.known })}
            </dd>
          </div>
          <div>
            <dt>{t("scenes:runBudgetUnknown")}</dt>
            <dd>{budgetQuestion.unknown}</dd>
          </div>
          <div>
            <dt>{t("scenes:runBudgetLimit")}</dt>
            <dd>
              {t("scenes:runBudgetDollars", { amount: budgetQuestion.limit })}
            </dd>
          </div>
          {budgetQuestion.next !== null && (
            <div>
              <dt>{t("scenes:runBudgetNewLimit")}</dt>
              <dd>
                {t("scenes:runBudgetDollars", { amount: budgetQuestion.next })}
              </dd>
            </div>
          )}
        </dl>
        {budgetQuestion.unsettled > 0 && (
          <p>
            <UnsettledCalls count={budgetQuestion.unsettled} />
          </p>
        )}
        {budgetQuestion.next === null && (
          <Notice tone="warning">{t("scenes:runBudgetEveryTime")}</Notice>
        )}
        <Estimate size={selected} />
      </Dialog>
    );
  }
  return (
    <Dialog
      open
      wide
      scrollBody
      busy={submitting}
      title={editTitle || t("scenes:runPreview")}
      restoreFocus={restoreFocus}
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
            onClick={() => send()}
          >
            {t("scenes:runSend")}
          </PrimaryAction>
        </>
      }
    >
      {base && (
        <>
          <p className={styles.editPreviewNote}>
            {t("scenes:editPreviewNote")}
          </p>
          <EditBaseText base={base} />
        </>
      )}
      {noRoom ? (
        <Notice tone="warning">
          {noRoom.code === "scenes.revise_no_room"
            ? typeof noRoom.params.length === "number" &&
              typeof noRoom.params.limit === "number"
              ? t("scenes:reviseNoRoom", {
                  length: numbers.format(noRoom.params.length),
                  limit: numbers.format(noRoom.params.limit),
                })
              : noRoom.message
            : t("scenes:continueNoRoom")}{" "}
          {t("scenes:editNotSent")}
        </Notice>
      ) : query.error ? (
        base &&
        query.error instanceof ApiError &&
        query.error.status === 404 ? (
          <Notice tone="warning">{t("scenes:editBaseMissing")}</Notice>
        ) : (
          <ErrorState
            heading="h3"
            message={query.error.message}
            retry={
              refreshBase &&
              query.error instanceof ApiError &&
              query.error.code === "revision_conflict"
                ? refreshBase
                : () => void query.refetch()
            }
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
        )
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
          {preview.unsettled_calls > 0 && (
            <p>
              <UnsettledCalls count={preview.unsettled_calls} />
            </p>
          )}
          {preview.budget_unreliable && (
            <Notice tone="warning">{t("scenes:runBudgetUnreliable")}</Notice>
          )}
          {preview.price_unavailable && (
            <Notice tone="warning">{t("scenes:runNoPrice")}</Notice>
          )}
          <Estimate size={selected} />
          {base && request.tool === "scene_continue" && (
            <p>
              {t("scenes:continueRemaining", {
                count: proseLimit - Array.from(base.text).length,
              })}
            </p>
          )}
          {request.instruction && (
            <p className={styles.previewInstruction}>
              {t("scenes:editInstruction")}{" "}
              <span lang={project.writing_language}>{request.instruction}</span>
            </p>
          )}
          <fieldset disabled={submitting}>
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
          {!selected.available && (
            <Notice tone="warning">{t("scenes:runTooLarge")}</Notice>
          )}
          <div className={styles.contextSummary}>
            <p>
              {t("scenes:runContextSummary", {
                name: name(selected.context_size),
                common: selected.common_characters,
                calls: list.format(
                  selected.per_call_characters.map((count, index) =>
                    t("scenes:runCallMaterial", { count, index: index + 1 }),
                  ),
                ),
              })}
            </p>
            <p>
              {alternate
                ? t("scenes:runContextAlternative", {
                    cut: cutSummary,
                    name: name(alternate.context_size),
                    common: alternate.common_characters,
                  })
                : cutSummary}
            </p>
          </div>
          <div className={styles.materialScroll}>
            <table className={styles.materials}>
              <thead>
                <tr>
                  <th scope="col">{t("scenes:runMaterials")}</th>
                  <th scope="col">{t("scenes:runStandard")}</th>
                  <th scope="col">{t("scenes:runWide")}</th>
                  <th scope="col">{t("scenes:runScopeAndCuts")}</th>
                </tr>
              </thead>
              <tbody>
                {blocks.map((label, block) => {
                  const standardChars = standard?.common_blocks.find(
                    (entry) => entry.block === block,
                  )?.characters;
                  const wideChars = wide?.common_blocks.find(
                    (entry) => entry.block === block,
                  )?.characters;
                  const blockCuts = preview.sizes.flatMap((entry) =>
                    entry.cut_details
                      .filter((cut) => cutBlocks[cut.kind] === block)
                      .map((cut) => ({ ...cut, size: entry.context_size })),
                  );
                  if (
                    standardChars === undefined &&
                    wideChars === undefined &&
                    !blockCuts.length
                  )
                    return null;
                  return (
                    <tr key={block}>
                      <th scope="row">{label}</th>
                      <td>{standardChars ?? "—"}</td>
                      <td>{wideChars ?? "—"}</td>
                      <td>
                        {blockCuts.length
                          ? blockCuts.map((cut, index) => {
                              const titles = (cut.ids ?? []).flatMap(
                                (id) => names.get(id) ?? [],
                              );
                              return (
                                <div key={index}>
                                  {name(cut.size)}
                                  {" · "}
                                  {t(`common:codes.ContextCutKind.${cut.kind}`)}
                                  {" · "}
                                  {t("scenes:runCutCounts", {
                                    omitted: cut.omitted ?? 0,
                                    shortened: cut.shortened ?? 0,
                                  })}
                                  {titles.length > 0 && (
                                    <div lang={project.writing_language}>
                                      {titles.join(
                                        t("scenes:versionSeparator"),
                                      )}
                                    </div>
                                  )}
                                </div>
                              );
                            })
                          : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {selected.pov_shortened && <p>{t("scenes:runPovShortened")}</p>}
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
