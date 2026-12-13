import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { newId } from "../../shared/browser";
import { Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { isActiveRun, useRunPoller } from "../../shared/useRunPoller";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import {
  listDeletedScenes,
  readSceneRun,
  SceneRunCost,
  stopSceneRun,
} from "../scenes/public";
import {
  latestRun,
  listScriptRuns,
  previewRun,
  scriptKeys,
  startRun,
} from "./data";
import type { Mark, Run, RunPreview, Scene, Tier } from "./data";
import styles from "./Script.module.css";

type Plan = {
  rows: Scene[];
  first: number;
  ids: string[];
  previous: string | null;
  session: string;
};
type Budget = {
  scene_id: string;
  known_cost_usd: string;
  unknown_cost_calls: number;
  budget_usd: string;
  new_budget_usd: string | null;
};
type Prompt = {
  token: string;
  budget: Budget[];
  noRoom: RunPreview["no_room"];
};
type PlannedScene = {
  id: string;
  number: number;
  leftOut: boolean;
  estimate?: RunPreview["estimate"];
};
type Receipt = {
  session: string;
  missing: string[];
  order?: PlannedScene[];
};

function remainingCost(ids: string[], order: PlannedScene[]) {
  function nanos(usd: string) {
    if (!/^\d+(?:\.\d{1,9})?$/u.test(usd)) return undefined;
    const [dollars, fraction = ""] = usd.split(".");
    return BigInt(dollars + fraction.padEnd(9, "0"));
  }
  function usd(amount: bigint) {
    const digits = String(amount).padStart(10, "0");
    const fraction = digits.slice(-9).replace(/0+$/u, "");
    return fraction
      ? `${digits.slice(0, -9)}.${fraction}`
      : digits.slice(0, -9);
  }
  let low = 0n;
  let high = 0n;
  for (const id of ids) {
    const estimate = order.find((row) => row.id === id)?.estimate;
    if (
      !estimate ||
      typeof estimate.low_usd !== "string" ||
      typeof estimate.high_usd !== "string"
    )
      return;
    const minimum = nanos(estimate.low_usd);
    const maximum = nanos(estimate.high_usd);
    if (minimum === undefined || maximum === undefined) return;
    low += minimum;
    high += maximum;
  }
  return { low: usd(low), high: usd(high) };
}

function budgetRow(value: unknown): value is Budget {
  if (!value || typeof value !== "object") return false;
  const row = value as Partial<Budget>;
  return (
    typeof row.scene_id === "string" &&
    typeof row.known_cost_usd === "string" &&
    typeof row.unknown_cost_calls === "number" &&
    typeof row.budget_usd === "string" &&
    (row.new_budget_usd === null || typeof row.new_budget_usd === "string")
  );
}

function noRoomRow(value: unknown): value is RunPreview["no_room"][number] {
  if (!value || typeof value !== "object") return false;
  const row = value as Partial<RunPreview["no_room"][number]>;
  return (
    typeof row.scene_id === "string" &&
    typeof row.length === "number" &&
    typeof row.limit === "number"
  );
}

function savedSession(key: string): Receipt | undefined {
  try {
    const value = JSON.parse(
      sessionStorage.getItem(key) ?? "null",
    ) as Partial<Receipt> | null;
    if (
      typeof value?.session === "string" &&
      Array.isArray(value.missing) &&
      value.missing.every((id) => typeof id === "string")
    )
      return {
        session: value.session,
        missing: value.missing,
        order: Array.isArray(value.order)
          ? value.order.filter(
              ({ id, number, leftOut }) =>
                typeof id === "string" &&
                Number.isInteger(number) &&
                typeof leftOut === "boolean",
            )
          : undefined,
      };
  } catch {
    return undefined;
  }
}

export function ScriptRuns({
  project,
  current,
  rows,
  marks,
  blocked,
  adapted,
  chosen,
  chosenScenes,
  onProgress,
  children,
}: {
  project: string;
  current: Scene;
  rows: Scene[];
  marks: ReadonlyMap<string, Mark>;
  blocked: boolean;
  adapted: boolean;
  chosen: boolean;
  chosenScenes: ReadonlySet<string>;
  onProgress(run: Run | undefined): void;
  children: ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const account = useSignedInUser();
  const storage = JSON.stringify(["screenplay-run", account.id, project]);
  const [receipt, setReceipt] = useState(() => savedSession(storage));
  const session = receipt?.session;
  const [plan, setPlan] = useState<Plan>();
  const [tier, setTier] = useState<Tier>("strong");
  const [question, setQuestion] = useState<Prompt>();
  const [runId, setRunId] = useState<string>();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [pastRun, setPastRun] = useState<string>();
  const [failure, setFailure] = useState<string>();
  const [requoted, setRequoted] = useState(false);
  const [unknown, setUnknown] = useState(false);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const knownNames = useRef(new Map<string, string>());
  useEffect(() => {
    for (const { id, title } of rows) knownNames.current.set(id, title);
  }, [rows]);
  const names = new Map([
    ...knownNames.current,
    ...rows.map(({ id, title }) => [id, title] as const),
  ]);
  const latest = useQuery({
    queryKey: scriptKeys.runs(project),
    queryFn: ({ signal }) => latestRun(api, project, undefined, signal),
  });
  const recovery = useQuery({
    queryKey: scriptKeys.runs(project, session ?? "pending"),
    enabled: Boolean(session),
    queryFn: ({ signal }) => latestRun(api, project, session, signal),
  });
  const accepted = recovery.data?.id ?? runId;
  const activeId =
    latest.data && isActiveRun(latest.data)
      ? latest.data.id
      : (accepted ?? latest.data?.id);
  const progress = useRunPoller<Run>({
    queryKey: scriptKeys.run(project, activeId ?? ""),
    enabled: Boolean(activeId),
    queryFn: ({ signal }) => readSceneRun(api, project, activeId!, signal),
  });
  const summary = progress.data;
  const active = isActiveRun(summary ?? latest.data ?? undefined);
  const history = useInfiniteQuery({
    queryKey: scriptKeys.history(project),
    enabled: historyOpen && !active,
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      listScriptRuns(api, project, { offset: pageParam, limit: 20 }, signal),
    getNextPageParam: (page, _pages, offset) =>
      page.length === 20 ? offset + page.length : undefined,
  });
  const past = useQuery({
    queryKey: scriptKeys.run(project, pastRun ?? ""),
    enabled: Boolean(pastRun && !active),
    queryFn: ({ signal }) => readSceneRun(api, project, pastRun!, signal),
  });
  const preview = useQuery({
    queryKey: scriptKeys.preview(project, [
      plan?.session ?? "",
      tier,
      ...(plan?.ids ?? []),
    ]),
    enabled: Boolean(plan?.ids.length),
    queryFn: ({ signal }) => previewRun(api, project, plan!.ids, tier, signal),
  });
  const checked = preview.data;
  useEffect(() => onProgress(summary), [summary, onProgress]);
  useEffect(() => {
    if (!accepted) return;
    setUnknown(false);
    void cache.invalidateQueries({
      queryKey: scriptKeys.runs(project),
      exact: true,
    });
  }, [accepted, cache, project]);
  useEffect(() => {
    if (summary && !isActiveRun(summary))
      void cache.invalidateQueries({ queryKey: scriptKeys.history(project) });
  }, [summary, cache, project]);

  function remember(next?: Receipt) {
    setReceipt(next);
    try {
      if (next) sessionStorage.setItem(storage, JSON.stringify(next));
      else sessionStorage.removeItem(storage);
    } catch {
      /* The server still guards the current submission by its session ID. */
    }
  }

  function keepReceipt(next: Receipt) {
    try {
      sessionStorage.setItem(
        `${storage}:${next.session}`,
        JSON.stringify(next),
      );
    } catch {
      // The current run still has its order in memory.
    }
  }

  function prepare(count: number) {
    if (blocked || inFlight.current || !latest.isSuccess || active) return;
    const index = rows.findIndex(({ id }) => id === current.id);
    if (index < 0) return;
    const first = index + Number(count > 1 && chosen);
    const selected = rows.slice(first, first + count);
    if (!selected.length) return;
    const hasProse = selected.some(
      ({ id, chosen_version_id }) =>
        !marks.get(id)?.left_out && chosen_version_id,
    );
    const ids = hasProse
      ? selected.flatMap(({ id, chosen_version_id }) =>
          marks.get(id)?.left_out || chosen_version_id ? [id] : [],
        )
      : [];
    setFailure(undefined);
    setQuestion(undefined);
    setRequoted(false);
    setPastRun(undefined);
    setPlan({
      rows: selected,
      first,
      ids,
      previous: latest.data?.id ?? null,
      session: newId(),
    });
  }

  async function submit(skipBudget?: boolean) {
    if (!plan || !checked || !checked.calls || inFlight.current || blocked)
      return;
    const request = question && {
      token: question.token,
      skipBudget: Boolean(skipBudget),
      skipNoRoom: question.noRoom.length > 0,
    };
    inFlight.current = true;
    setBusy(true);
    setFailure(undefined);
    setRunId(undefined);
    const submission = {
      session: plan.session,
      missing: plan.rows
        .filter(({ id }) => !plan.ids.includes(id))
        .map(({ id }) => id),
      order: plan.rows.map(({ id }, index) => ({
        id,
        number: plan.first + index + 1,
        leftOut: Boolean(marks.get(id)?.left_out),
        estimate: checked.scenes.find(({ scene_id }) => scene_id === id)
          ?.estimate,
      })),
    };
    remember(submission);
    keepReceipt(submission);
    try {
      const run = await startRun(
        api,
        project,
        plan.ids,
        plan.session,
        plan.previous,
        checked.context_digest,
        tier,
        request,
      );
      setRunId(run.id);
      setPlan(undefined);
      setQuestion(undefined);
    } catch (error) {
      if (error instanceof ApiError) {
        const token = error.params.confirmation;
        if (
          typeof token === "string" &&
          [
            "scenes.screenplay_budget_reached",
            "scenes.adaptation_no_room",
          ].includes(error.code)
        ) {
          const budget = Array.isArray(error.params.scenes)
            ? error.params.scenes.filter(budgetRow)
            : [];
          setRequoted(Boolean(question));
          setQuestion({
            token,
            budget,
            noRoom: Array.isArray(error.params.no_room)
              ? error.params.no_room.filter(noRoomRow)
              : [],
          });
          setFailure(error.message);
          remember();
          return;
        }
        const existing = error.params.run_id;
        if (
          error.code === "scenes.budget_confirmation_used" &&
          typeof existing === "string"
        ) {
          setRunId(existing);
          setPlan(undefined);
          return;
        }
        if (error.status > 0 && error.status < 500) {
          setFailure(error.message);
          remember();
          if (
            error.code === "scenes.budget_confirmation_stale" ||
            error.params.context_changed === true
          ) {
            setFailure(
              error.params.context_changed === true
                ? t("script:contextChanged")
                : t("script:budgetNoLongerApplies"),
            );
            setQuestion(undefined);
            setRequoted(true);
            void preview.refetch();
            return;
          }
          if (error.code === "scenes.submission_changed") {
            setPlan(undefined);
            setQuestion(undefined);
            void latest.refetch();
          }
          return;
        }
      }
      setPlan(undefined);
      setUnknown(true);
      void recovery.refetch();
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  async function cancel() {
    if (!summary || !isActiveRun(summary) || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setFailure(undefined);
    try {
      await stopSceneRun(api, project, summary.id);
    } catch (error) {
      if (error instanceof ApiError) setFailure(error.message);
    } finally {
      await progress.refetch();
      inFlight.current = false;
      setBusy(false);
    }
  }

  const unresolved = unknown || Boolean(session && !accepted && !plan);
  const shown = pastRun && !active ? past.data : summary;
  const shownReceipt =
    shown?.session_id === session
      ? receipt
      : shown?.session_id
        ? savedSession(`${storage}:${shown.session_id}`)
        : undefined;
  const missing = shownReceipt?.missing ?? [];
  const running = !latest.isSuccess || active || busy || unresolved;
  const outcomes = shown?.scene_outcomes ?? [];
  const results = shownReceipt?.order
    ? shownReceipt.order
    : [...outcomes.map(({ scene_id }) => scene_id), ...missing]
        .map((id) => ({
          id,
          number: rows.findIndex((row) => row.id === id) + 1,
          leftOut: false,
        }))
        .sort((a, b) => (a.number || Infinity) - (b.number || Infinity));
  const deleted = useQuery({
    queryKey: scriptKeys.deletedScenes(project),
    enabled: results.some(({ id }) => !names.has(id)),
    queryFn: ({ signal }) => listDeletedScenes(api, project, signal),
  });
  const deletedNames = new Map(
    deleted.data?.map(({ id, title }) => [id, title]),
  );
  const budgetCount = question?.budget.length ?? 0;
  const noRoomCount = question?.noRoom.length ?? 0;
  const otherCalls = (checked?.calls ?? 0) - budgetCount;
  const plannedCall = summary?.scene_outcomes?.find(
    ({ outcome }) => outcome === "running",
  );
  const liveScene = summary?.writing?.scene_id ?? plannedCall?.scene_id;
  const remaining = outcomes
    .filter(
      ({ scene_id, outcome }) =>
        outcome === "pending" && scene_id !== liveScene,
    )
    .map(({ scene_id }) => scene_id);
  const remainingEstimate =
    remaining.length && remainingCost(remaining, results);
  const closePreview = () => {
    setPlan(undefined);
    setQuestion(undefined);
  };
  return (
    <section className={styles.runs} aria-label={t("script:adapt")}>
      <div className={styles.actions}>
        <PrimaryAction
          disabled={
            blocked ||
            running ||
            !current.chosen_version_id ||
            marks.get(current.id)?.left_out
          }
          onClick={() => prepare(1)}
        >
          {adapted ? t("script:adaptAgain") : t("script:adaptOne")}
        </PrimaryAction>
        <QuietAction
          disabled={
            blocked || running || (chosen && rows.at(-1)?.id === current.id)
          }
          onClick={() => prepare(10)}
        >
          {t("script:adaptTen")}
        </QuietAction>
      </div>
      {latest.error && (
        <ErrorState
          message={latest.error.message}
          retry={() => void latest.refetch()}
        />
      )}
      {unresolved && (
        <Notice
          tone="warning"
          action={
            <QuietAction
              disabled={recovery.isFetching}
              onClick={() => void recovery.refetch()}
            >
              {t("script:findRun")}
            </QuietAction>
          }
        >
          {t("script:startUnknown")}
          {recovery.isSuccess && !recovery.data && (
            <QuietAction
              onClick={async () => {
                const found = await recovery.refetch();
                if (found.isSuccess && !found.data) {
                  remember();
                  setUnknown(false);
                  await latest.refetch();
                }
              }}
            >
              {t("script:resetRun")}
            </QuietAction>
          )}
        </Notice>
      )}
      {failure && !plan && <Notice tone="warning">{failure}</Notice>}
      {progress.error && (
        <ErrorState
          message={progress.error.message}
          retry={() => void progress.refetch()}
        />
      )}
      {active && summary && (
        <div className={styles.runProgress} aria-live="polite">
          <strong>
            {liveScene && names.get(liveScene)}{" "}
            {t("script:progress", {
              position:
                summary.writing?.position ??
                Math.max(
                  1,
                  outcomes.filter(({ outcome }) =>
                    ["saved", "unfinished", "refused", "empty"].includes(
                      outcome,
                    ),
                  ).length + 1,
                ),
              total:
                summary.writing?.total ??
                outcomes.filter(
                  ({ outcome }) =>
                    !["left_out", "no_room", "over_budget", "skipped"].includes(
                      outcome,
                    ),
                ).length,
            })}
          </strong>
          <span>
            <SceneRunCost {...summary} active />
            {remaining.length > 0 && (
              <>
                {" "}
                ·{" "}
                {remainingEstimate
                  ? t("script:remainingEstimate", remainingEstimate)
                  : t("script:remainingUnknown", { count: remaining.length })}
              </>
            )}
          </span>
          <QuietAction disabled={busy} onClick={() => void cancel()}>
            {t("script:stop")}
          </QuietAction>
        </div>
      )}
      {children}
      {(summary || historyOpen) && !active && (
        <section
          className={styles.runResults}
          aria-label={t("script:runResults")}
        >
          <details
            open={historyOpen}
            onToggle={(event) => setHistoryOpen(event.currentTarget.open)}
          >
            <summary>{t("script:previousRuns")}</summary>
            {history.isPending ? (
              <LoadingState />
            ) : history.error ? (
              <ErrorState
                message={history.error.message}
                retry={() => void history.refetch()}
              />
            ) : (
              <Field
                label={t("script:runResults")}
                control={(props) => (
                  <select
                    {...props}
                    value={pastRun ?? ""}
                    onChange={(event) =>
                      setPastRun(event.target.value || undefined)
                    }
                  >
                    <option value="">{t("script:mostRecentRun")}</option>
                    {history.data?.pages
                      .flat()
                      .filter(({ id }) => id !== summary?.id)
                      .map(({ id, created_at, status }) => (
                        <option key={id} value={id}>
                          {t("script:historyRun", {
                            date: new Intl.DateTimeFormat(i18n.language, {
                              dateStyle: "short",
                              timeStyle: "medium",
                            }).format(new Date(created_at)),
                            status: t(`common:codes.RunStatus.${status}`),
                          })}
                        </option>
                      ))}
                  </select>
                )}
              />
            )}
            {history.hasNextPage && (
              <QuietAction
                disabled={history.isFetchingNextPage}
                onClick={() => void history.fetchNextPage()}
              >
                {t("script:olderRuns")}
              </QuietAction>
            )}
          </details>
          {pastRun && past.isPending && <LoadingState />}
          {pastRun && past.error && (
            <ErrorState
              message={past.error.message}
              retry={() => void past.refetch()}
            />
          )}
          {shown && (
            <div className={styles.actions}>
              <strong>{t(`common:codes.RunStatus.${shown.status}`)}</strong>
              <SceneRunCost {...shown} />
            </div>
          )}
          {shown?.error_message && <p>{shown.error_message}</p>}
          {results.length > 0 && (
            <ol className={styles.resultList}>
              {results.map(({ id, number, leftOut }) => {
                const result = outcomes.find(({ scene_id }) => scene_id === id);
                const outcome =
                  result?.outcome ??
                  (leftOut
                    ? "left_out"
                    : missing.includes(id)
                      ? null
                      : "unavailable");
                const remarks = shown?.items.filter(
                  ({ content }) =>
                    content.scene_id === id && typeof content.text === "string",
                );
                return (
                  <li key={id}>
                    <div className={styles.resultRow}>
                      <span>{number || ""}</span>
                      <strong>
                        {names.get(id) ??
                          deletedNames.get(id) ??
                          t("script:unavailableScene")}
                      </strong>
                      <span>
                        {outcome
                          ? t(`common:codes.ScreenplayOutcome.${outcome}`)
                          : t("script:noProse")}
                      </span>
                      <span>
                        {result?.known_cost_usd != null ? (
                          <SceneRunCost {...result} />
                        ) : outcome &&
                          [
                            "saved",
                            "empty",
                            "unfinished",
                            "refused",
                            "failed",
                            "interrupted",
                            "running",
                            "cancelled",
                          ].includes(outcome) ? (
                          t("scenes:runCostUnknown")
                        ) : (
                          t("script:noCall")
                        )}
                      </span>
                    </div>
                    {remarks?.map(({ id, content }) => (
                      <details key={id} className={styles.remarks} open>
                        <summary>{t("script:runRemarks")}</summary>
                        <p>{String(content.text)}</p>
                      </details>
                    ))}
                  </li>
                );
              })}
            </ol>
          )}
        </section>
      )}
      {plan && (
        <Dialog
          open
          scrollBody
          busy={busy}
          title={t("script:adaptPreview")}
          onOpenChange={(open) => {
            if (!open) closePreview();
          }}
        >
          <p>
            {t("script:previewScope", {
              title: plan.rows[0]?.title,
              start: plan.first + 1,
              count: plan.rows.length,
            })}
          </p>
          <Field
            label={t("script:tier")}
            control={(props) => (
              <select
                {...props}
                value={tier}
                disabled={busy}
                onChange={(event) => {
                  setTier(event.target.value === "fast" ? "fast" : "strong");
                  setQuestion(undefined);
                  setRequoted(false);
                  setFailure(undefined);
                }}
              >
                <option value="strong">{t("script:strong")}</option>
                <option value="fast">{t("script:fast")}</option>
              </select>
            )}
          />
          {preview.isPending && Boolean(plan.ids.length) && <LoadingState />}
          {preview.error && (
            <ErrorState
              message={preview.error.message}
              retry={() => void preview.refetch()}
            />
          )}
          {failure && <Notice tone="warning">{failure}</Notice>}
          {requoted && <p role="status">{t("script:budgetUpdated")}</p>}
          <ol className={styles.runPlan}>
            {plan.rows.map((scene, index) => {
              const quote = checked?.scenes.find(
                ({ scene_id }) => scene_id === scene.id,
              );
              const noRoom = (question?.noRoom ?? checked?.no_room)?.find(
                ({ scene_id }) => scene_id === scene.id,
              );
              const budget = question?.budget.find(
                ({ scene_id }) => scene_id === scene.id,
              );
              return (
                <li key={scene.id}>
                  <strong>
                    {plan.first + index + 1} · {scene.title}
                  </strong>
                  <div>
                    {marks.get(scene.id)?.left_out ? (
                      <p>{t("script:leftOut")}</p>
                    ) : !scene.chosen_version_id ? (
                      <p>{t("script:noProse")}</p>
                    ) : noRoom ? (
                      <p>{t("script:noRoom", noRoom)}</p>
                    ) : (
                      quote && (
                        <>
                          <p>
                            {chosenScenes.has(scene.id)
                              ? t("script:adaptAgain")
                              : t("script:adaptRow")}
                            {!question && quote.budget_reached && (
                              <> · {t("script:budgetPreview")}</>
                            )}
                          </p>
                          {budget && (
                            <>
                              <p>
                                {budget.new_budget_usd === null
                                  ? t("script:budgetEveryRun", budget)
                                  : t("script:atBudget", budget)}
                              </p>
                              {budget.new_budget_usd !== null && (
                                <p>{t("script:newLimit", budget)}</p>
                              )}
                              {budget.unknown_cost_calls > 0 && (
                                <p>
                                  {t("scenes:runCostUnknownCount", {
                                    count: budget.unknown_cost_calls,
                                  })}
                                </p>
                              )}
                            </>
                          )}
                        </>
                      )
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
          {checked && (
            <>
              <p>{t("script:calls", { count: checked.calls })}</p>
              <CostRange estimate={checked.estimate} />
              {checked.budget_unreliable && (
                <p>
                  {checked.pricing_status === "missing_price"
                    ? t("script:noPrice")
                    : t("script:budgetUnreliable")}
                </p>
              )}
            </>
          )}
          <details>
            <summary>{t("script:sent")}</summary>
            <p>{t("script:sentDetails")}</p>
            <ul>
              {checked?.scenes.map((quote) => (
                <li key={quote.scene_id}>
                  <strong>{names.get(quote.scene_id)}</strong>{" "}
                  {t("script:callSize", quote)}
                  <CostRange estimate={quote.estimate} />
                </li>
              ))}
            </ul>
          </details>
          <div className={styles.actions}>
            <QuietAction disabled={busy} onClick={closePreview}>
              {t("patterns:cancel")}
            </QuietAction>
            {budgetCount > 0 && (
              <QuietAction
                disabled={busy || active || preview.isFetching}
                onClick={() => void submit(false)}
              >
                {plan.rows.length === 1
                  ? t("script:allowSingle")
                  : noRoomCount
                    ? t("script:allowBudgetSkipNoRoom", { count: noRoomCount })
                    : t("script:allowBudget")}
              </QuietAction>
            )}
            {(!budgetCount || otherCalls > 0) && (
              <PrimaryAction
                disabled={
                  busy || !checked?.calls || active || preview.isFetching
                }
                onClick={() => void submit(Boolean(budgetCount))}
              >
                {budgetCount
                  ? noRoomCount
                    ? t("script:skipBoth", {
                        count: otherCalls,
                        noRoom: noRoomCount,
                      })
                    : t("script:skipBudget", {
                        count: otherCalls,
                        noRoom: noRoomCount,
                      })
                  : noRoomCount
                    ? t("script:skipNoRoom", {
                        count: noRoomCount,
                        other: otherCalls,
                      })
                    : t("script:start")}
              </PrimaryAction>
            )}
          </div>
        </Dialog>
      )}
    </section>
  );
}

function CostRange({ estimate }: { estimate: RunPreview["estimate"] }) {
  const { t } = useTranslation();
  return (
    <p>
      {estimate
        ? t("script:estimate", {
            low: estimate.low_usd,
            high: estimate.high_usd,
          })
        : t("scenes:runEstimateUnknown")}
    </p>
  );
}
