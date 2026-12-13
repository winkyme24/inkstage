import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { isActiveRun, useRunPoller } from "../../shared/useRunPoller";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { readSceneRun, SceneRunCost, stopSceneRun } from "../scenes/public";
import { latestRun, previewRun, scriptKeys, startRun } from "./data";
import type { Mark, Run, RunPreview, Scene, Tier } from "./data";
import styles from "./Script.module.css";

type Plan = {
  rows: Scene[];
  ids: string[];
  previous: string | null;
  session: string;
};
type Prompt = { token: string; budget: string[]; noRoom: boolean };
type Receipt = { session: string; missing: string[] };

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
      return { session: value.session, missing: value.missing };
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
  onProgress,
}: {
  project: string;
  current: Scene;
  rows: Scene[];
  marks: ReadonlyMap<string, Mark>;
  blocked: boolean;
  adapted: boolean;
  onProgress(run: Run | undefined): void;
}) {
  const { t } = useTranslation();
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
  const [failure, setFailure] = useState<string>();
  const [unknown, setUnknown] = useState(false);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const names = new Map(rows.map((row) => [row.id, row.title]));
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

  function remember(next?: Receipt) {
    setReceipt(next);
    try {
      if (next) sessionStorage.setItem(storage, JSON.stringify(next));
      else sessionStorage.removeItem(storage);
    } catch {
      /* The server still guards the current submission by its session ID. */
    }
  }

  function prepare(count: number) {
    if (blocked || inFlight.current || !latest.isSuccess || active) return;
    const index = rows.findIndex(({ id }) => id === current.id);
    if (index < 0) return;
    const selected = rows.slice(index, index + count);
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
    setPlan({
      rows: selected,
      ids,
      previous: latest.data?.id ?? null,
      session: crypto.randomUUID(),
    });
  }

  async function submit(skipBudget?: boolean) {
    if (!plan || !checked || !checked.calls || inFlight.current || blocked)
      return;
    const request = question && {
      token: question.token,
      skipBudget: Boolean(skipBudget),
      skipNoRoom: question.noRoom,
    };
    inFlight.current = true;
    setBusy(true);
    setFailure(undefined);
    setRunId(undefined);
    remember({
      session: plan.session,
      missing: plan.rows
        .filter(({ id }) => !plan.ids.includes(id))
        .map(({ id }) => id),
    });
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
            ? error.params.scenes.flatMap((item: unknown) => {
                if (
                  typeof item !== "object" ||
                  item === null ||
                  !("scene_id" in item) ||
                  typeof item.scene_id !== "string"
                )
                  return [];
                return [item.scene_id];
              })
            : [];
          setQuestion({
            token,
            budget,
            noRoom: error.code === "scenes.adaptation_no_room",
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
        setFailure(error.message);
        if (error.status > 0 && error.status < 500) {
          remember();
          if (
            [
              "scenes.budget_confirmation_stale",
              "scenes.submission_changed",
            ].includes(error.code)
          ) {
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
  const missing =
    summary?.session_id === session ? (receipt?.missing ?? []) : [];
  const running = !latest.isSuccess || active || busy || unresolved;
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
        <QuietAction disabled={blocked || running} onClick={() => prepare(10)}>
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
      {summary && (
        <section
          className={styles.runResults}
          aria-label={t("script:runResults")}
        >
          <div className={styles.actions}>
            <strong>{t(`common:codes.RunStatus.${summary.status}`)}</strong>
            <SceneRunCost {...summary} active={isActiveRun(summary)} />
            {isActiveRun(summary) && (
              <QuietAction disabled={busy} onClick={() => void cancel()}>
                {t("script:stop")}
              </QuietAction>
            )}
          </div>
          {summary.writing && (
            <p>
              {t("script:progress", {
                position: summary.writing.position,
                total: summary.writing.total,
              })}
            </p>
          )}
          {Boolean(summary.scene_outcomes?.length || missing.length) && (
            <ol>
              {summary.scene_outcomes?.map(({ scene_id, outcome }) => (
                <li key={scene_id}>
                  {names.get(scene_id) ?? t("script:unavailableScene")} ·{" "}
                  {t(`common:codes.ScreenplayOutcome.${outcome}`)}
                </li>
              ))}
              {missing.map((id) => (
                <li key={id}>
                  {names.get(id) ?? t("script:unavailableScene")} ·{" "}
                  {t("script:noProse")}
                </li>
              ))}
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
            if (!open) {
              setPlan(undefined);
              setQuestion(undefined);
            }
          }}
        >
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
          <ol className={styles.runPlan}>
            {plan.rows.map((scene) => {
              const quote = checked?.scenes.find(
                ({ scene_id }) => scene_id === scene.id,
              );
              const noRoom = checked?.no_room.find(
                ({ scene_id }) => scene_id === scene.id,
              );
              return (
                <li key={scene.id}>
                  <strong>{scene.title}</strong>
                  {marks.get(scene.id)?.left_out ? (
                    <p>{t("script:leftOut")}</p>
                  ) : !scene.chosen_version_id ? (
                    <p>{t("script:noProse")}</p>
                  ) : noRoom ? (
                    <p>{t("script:noRoom", noRoom)}</p>
                  ) : (
                    quote && (
                      <>
                        <p>{t("script:callSize", quote)}</p>
                        <CostRange estimate={quote.estimate} />
                        {quote.budget_reached && (
                          <p>{t("script:atBudget", quote)}</p>
                        )}
                      </>
                    )
                  )}
                </li>
              );
            })}
          </ol>
          {checked && (
            <>
              <p>{t("script:calls", { count: checked.calls })}</p>
              <CostRange estimate={checked.estimate} />
            </>
          )}
          <details>
            <summary>{t("script:sent")}</summary>
            <p>{t("script:sentDetails")}</p>
          </details>
          {question && (
            <ul>
              {question.budget.map((id) => (
                <li key={id}>
                  {names.get(id) ?? t("script:unavailableScene")}
                </li>
              ))}
            </ul>
          )}
          <div className={styles.actions}>
            {question && question.budget.length > 0 && (
              <QuietAction
                disabled={
                  busy || question.budget.length >= (checked?.calls ?? 0)
                }
                onClick={() => void submit(true)}
              >
                {t("script:skipBudget")}
              </QuietAction>
            )}
            <PrimaryAction
              disabled={busy || !checked?.calls || active}
              onClick={() => void submit(false)}
            >
              {question?.budget.length
                ? t("script:allowBudget")
                : question?.noRoom
                  ? t("script:skipNoRoom")
                  : t("script:start")}
            </PrimaryAction>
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
