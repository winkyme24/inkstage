import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Pagination } from "../../shared/Collection";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { outlineKeys } from "../outline/keys";
import type { OutlineData } from "../outline/outline-data";
import { compareOrdering, moveKey, orderingCounts } from "./arrangement";
import type { Move, Ordering } from "./arrangement";
import { refreshAdoption } from "./adoption-data";
import type { NodeIndex } from "./adoption-data";
import { ItemControls } from "./ItemControls";
import { adoptionKeys } from "./keys";
import { runPath } from "./queries";
import type { Item, Run } from "./queries";
import { outlineIndex } from "./selectionContext";
import { useHelpDraft } from "./useHelpDraft";
import styles from "./Arrange.module.css";

const pageSize = 24;

function PagedRows<T>({
  rows,
  row,
}: {
  rows: T[];
  row: (entry: T) => ReactNode;
}) {
  const [current, setCurrent] = useState(1);
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const page = Math.min(current, pages);
  const start = (page - 1) * pageSize;
  return (
    <>
      <ol className={styles.rows} start={start + 1}>
        {rows.slice(start, start + pageSize).map(row)}
      </ol>
      {pages > 1 && (
        <Pagination
          page={page}
          onPrevious={page > 1 ? () => setCurrent(page - 1) : undefined}
          onNext={page < pages ? () => setCurrent(page + 1) : undefined}
          quiet
        />
      )}
    </>
  );
}

export function ArrangeResult({
  projectId,
  run,
  item,
  index,
  language,
  openAdoption,
  startAgain,
  onCounts,
}: {
  projectId: string;
  run: Run;
  item: Item;
  index: NodeIndex;
  language: string;
  openAdoption: (id: string) => void;
  startAgain?: () => void;
  onCounts: (id: string, counts: ReturnType<typeof orderingCounts>) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const account = useSignedInUser();
  const choices = useId();
  const ordering = item.content as Ordering;
  const proposals = ordering.moves ?? [];
  const draft = useHelpDraft<{ omitted: string[] }>(
    {
      accountId: account.id,
      projectId,
      resource: "assist-arrange",
      resourceId: item.id,
    },
    ordering.title,
  );
  const omitted = draft.fields.omitted;
  const [initialAdoptionId] = useState(item.adoption_id);
  const active = useQuery({
    queryKey: adoptionKeys.active(projectId, item.id),
    retry: false,
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/assist/adoptions", {
          params: {
            path: { project_id: projectId },
            query: { active: true, item_id: item.id, limit: 1 },
          },
          signal,
        })
      ).data ?? [],
  });
  const [receipt, setReceipt] = useState<{
    id: string;
    readAt: number;
    elsewhere?: boolean;
    counts?: ReturnType<typeof orderingCounts>;
  }>();
  const [confirm, setConfirm] = useState(false);
  const receiptAction = useRef<HTMLButtonElement>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [latest, setLatest] = useState<NodeIndex>();
  const live = confirm && latest ? latest : index;
  const preview = useMemo(
    () => compareOrdering(live, proposals, run.manifest, omitted),
    [live, proposals, run.manifest, omitted],
  );
  const previewCounts = useMemo(
    () => orderingCounts(preview.placedMoves.values()),
    [preview.placedMoves],
  );
  const adopted = active.data?.[0];
  const id =
    adopted?.id ??
    (active.dataUpdatedAt <= (receipt?.readAt ?? 0) ? receipt?.id : undefined);
  const counts = adopted
    ? { pieces: adopted.pieces_placed, gaps: adopted.nodes_created }
    : ((id ? receipt?.counts : undefined) ??
      item.ordering_counts ??
      previewCounts);
  const { pieces, gaps } = counts;
  useEffect(() => {
    if (!id || adopted || receipt?.counts) onCounts(item.id, { pieces, gaps });
  }, [item.id, pieces, gaps, id, adopted, receipt?.counts, onCounts]);
  const adoptedElsewhere =
    id === receipt?.id ? receipt?.elsewhere : id !== initialAdoptionId;
  const knownChanges = new Set(preview.changed);
  if (
    error?.code === "assist.outline_changed" &&
    Array.isArray(error.params.changed)
  )
    for (const node of error.params.changed)
      if (typeof node === "string") knownChanges.add(node);
  const name = (nodeId: string) =>
    preview.titles.get(nodeId) ?? t("assist:unknownEffect");
  const leftovers = new Map(
    (ordering.leftover ?? [])
      .filter(({ node_id }) => live.get(node_id)?.position === null)
      .map(({ node_id, reason }) => [node_id, reason]),
  );
  for (const node of live.values()) {
    if (
      node.position !== null ||
      preview.placedMoves.has(node.id) ||
      leftovers.has(node.id)
    )
      continue;
    leftovers.set(
      node.id,
      omitted?.includes(node.id)
        ? t("assist:arrangeSkipped")
        : preview.refused.has(node.id)
          ? t("assist:arrangeRefused")
          : t("assist:arrangeNoPlace"),
    );
  }

  async function checkBeforeAdopting() {
    setChecking(true);
    try {
      await cache.refetchQueries(
        { queryKey: outlineKeys.tree(projectId), exact: true },
        { throwOnError: true },
      );
      const updated = cache.getQueryData<OutlineData>(
        outlineKeys.tree(projectId),
      );
      const refreshed = await active.refetch({ throwOnError: true });
      const adopted = refreshed.data?.[0];
      if (adopted) {
        setConfirm(false);
        void refreshAdoption(cache, projectId);
        return;
      }
      if (updated) setLatest(outlineIndex(updated));
    } catch (failure) {
      setError(
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:unexpected")),
      );
    } finally {
      setChecking(false);
    }
  }

  function refusal(move: Move) {
    switch (preview.refused.get(moveKey(move))) {
      case "piece":
        return t("assist:arrangePieceChanged");
      case "parent":
        return t("assist:arrangeParentMissing");
      case "after":
        return t("assist:arrangeNeighbourMissing");
      case "depth":
        return t("assist:arrangeTooDeep");
    }
  }

  async function adopt() {
    try {
      let adoptedId: string | undefined;
      await draft.save(async () => {
        const { data } = await api.POST(
          "/api/projects/{project_id}/assist/runs/{run_id}/items/{item_id}/adopt",
          {
            params: {
              path: { ...runPath(projectId, run.id), item_id: item.id },
            },
            body: {
              moves: [...preview.placedMoves.values()],
              accept_changes: knownChanges.size > 0,
            },
          },
        );
        adoptedId = data?.adoption.id;
        if (!adoptedId)
          throw new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      });
      if (!adoptedId) return false as const;
      setReceipt({ id: adoptedId, readAt: Date.now(), counts: previewCounts });
      setConfirm(false);
      void refreshAdoption(cache, projectId);
    } catch (failure) {
      const issue =
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      if (
        issue.code === "assist.already_adopted" &&
        typeof issue.params.adoption_id === "string"
      ) {
        setReceipt({
          id: issue.params.adoption_id,
          readAt: Date.now(),
          elsewhere: true,
        });
        setConfirm(false);
        void refreshAdoption(cache, projectId);
        return false as const;
      }
      setError(issue);
      if (
        issue.code === "assist.outline_changed" ||
        issue.code === "assist.anchor_changed" ||
        issue.status === 422
      )
        await checkBeforeAdopting();
      if (issue.status === 0) {
        const refreshed = await active.refetch();
        const adopted = refreshed.data?.[0];
        if (adopted) {
          setReceipt({ id: adopted.id, readAt: Date.now() });
          setConfirm(false);
          void refreshAdoption(cache, projectId);
        }
      }
      return false as const;
    }
  }

  function omit(key: string) {
    draft.change({ omitted: [...(omitted ?? []), key] });
  }

  return (
    <>
      {id ? (
        <Notice
          tone="success"
          action={
            <QuietAction ref={receiptAction} onClick={() => openAdoption(id)}>
              {t("assist:undoReview")}
            </QuietAction>
          }
        >
          {adoptedElsewhere
            ? t("assist:arrangeAdoptedElsewhere")
            : t("assist:optionAdopted")}
        </Notice>
      ) : (
        <>
          {(preview.refused.size > 0 || knownChanges.size > 0) && (
            <section
              className={styles.changeSummary}
              aria-label={t("assist:arrangeChangedTitle")}
            >
              {proposals
                .filter((move) => preview.refused.has(moveKey(move)))
                .map((move) => {
                  const key = moveKey(move);
                  return (
                    <div key={key}>
                      <p>
                        <strong lang={language}>
                          {"gap" in move ? move.title : name(key)}
                        </strong>
                        {" · "}
                        {refusal(move)}
                      </p>
                      <QuietAction
                        disabled={!draft.ready}
                        onClick={() => omit(key)}
                      >
                        {t("assist:arrangeOmit")}
                      </QuietAction>
                    </div>
                  );
                })}
              {[...knownChanges]
                .filter((node) => !preview.refused.has(node))
                .map((node) => (
                  <p key={node}>
                    <strong lang={language}>{name(node)}</strong>
                    {" · "}
                    {t("assist:arrangeDestinationChanged")}
                  </p>
                ))}
              {startAgain && (
                <QuietAction onClick={startAgain}>
                  {t("assist:startAgain")}
                </QuietAction>
              )}
            </section>
          )}
          <a className={styles.choiceLink} href={`#${choices}`}>
            {t("assist:arrangeAdjust")} <span aria-hidden="true">↓</span>
          </a>
          <div className={styles.comparison}>
            {[preview.before, preview.after].map((rows, column) => (
              <section key={column}>
                <h3>
                  {column === 0
                    ? t("assist:arrangeCurrent")
                    : t("assist:arrangeProposed")}
                </h3>
                {rows.length ? (
                  <PagedRows
                    rows={rows}
                    row={({ id: rowId, title, depth, move }) => (
                      <li
                        key={rowId}
                        data-depth={depth}
                        data-move={Boolean(move) || undefined}
                      >
                        <strong lang={language}>{title}</strong>
                        {move && (
                          <span className={styles.moveLabel}>
                            {"gap" in move
                              ? t("assist:proposedGap")
                              : t("assist:arrangePlaced")}
                          </span>
                        )}
                        {column === 0 && knownChanges.has(rowId) && (
                          <p className={styles.refusal}>
                            {t("assist:arrangeDestinationChanged")}
                          </p>
                        )}
                        {move && (
                          <p lang={language}>
                            {"gap" in move ? move.purpose : move.reason}
                          </p>
                        )}
                      </li>
                    )}
                  />
                ) : (
                  <p>{t("assist:arrangeEmpty")}</p>
                )}
              </section>
            ))}
          </div>
          <section id={choices} tabIndex={-1} className={styles.section}>
            <h3>{t("assist:ordering")}</h3>
            <PagedRows
              rows={proposals}
              row={(move) => {
                const key = moveKey(move);
                const title = "gap" in move ? move.title : name(key);
                const placement = preview.placedMoves.get(key) ?? move;
                return (
                  <li key={key}>
                    <label>
                      <input
                        type="checkbox"
                        checked={!omitted?.includes(key)}
                        disabled={!draft.ready}
                        onChange={(event) =>
                          draft.change({
                            omitted: event.target.checked
                              ? (omitted ?? []).filter((value) => value !== key)
                              : [...(omitted ?? []), key],
                          })
                        }
                      />
                      <strong lang={language}>{title}</strong>
                    </label>
                    <p>
                      {move.parent_id
                        ? t("assist:within", { title: name(move.parent_id) })
                        : t("assist:topLevel")}{" "}
                      ·{" "}
                      {placement.after_id
                        ? t("assist:after", { title: name(placement.after_id) })
                        : t("assist:atStart")}
                    </p>
                    <p lang={language}>
                      {"gap" in move ? move.purpose : move.reason}
                    </p>
                    {refusal(move) && (
                      <p className={styles.refusal}>{refusal(move)}</p>
                    )}
                  </li>
                );
              }}
            />
          </section>
          {leftovers.size > 0 && (
            <section className={styles.section}>
              <h3>{t("assist:leftover")}</h3>
              <PagedRows
                rows={[...leftovers]}
                row={([nodeId, reason]) => (
                  <li key={nodeId}>
                    <strong lang={language}>{name(nodeId)}</strong>
                    <p>{reason}</p>
                  </li>
                )}
              />
            </section>
          )}
          {(ordering.ideas?.length ?? 0) > 0 && (
            <section className={styles.section}>
              <h3>{t("assist:ideaSuggestions")}</h3>
              <PagedRows
                rows={ordering.ideas}
                row={(idea) => (
                  <li key={idea.idea_id}>
                    <p lang={language}>{idea.reason}</p>
                    {idea.after_id && (
                      <p>{t("assist:after", { title: name(idea.after_id) })}</p>
                    )}
                  </li>
                )}
              />
            </section>
          )}
          <section className={styles.section}>
            <h3>{t("assist:reasoning")}</h3>
            <p lang={language}>{ordering.holds_because}</p>
            <h4>{t("assist:tradeoffs")}</h4>
            <p lang={language}>{ordering.costs}</p>
          </section>
        </>
      )}
      {!draft.stored && (
        <Notice tone="warning">{t("assist:storageFailed")}</Notice>
      )}
      {draft.other && (
        <QuietAction onClick={draft.recover}>{t("assist:recover")}</QuietAction>
      )}
      {!id && active.isPending && <LoadingState />}
      {!id && active.error && (
        <ErrorState
          message={active.error.message}
          retry={() => void active.refetch()}
          heading="h3"
        />
      )}
      {!id && preview.refused.size === 0 && preview.placedMoves.size === 0 && (
        <Notice tone="warning">{t("assist:arrangeSelectMove")}</Notice>
      )}
      <ItemControls
        projectId={projectId}
        item={id ? { ...item, adoption_id: id } : item}
        title={ordering.title}
        trailing={
          !id &&
          run.status === "succeeded" &&
          item.state !== "dismissed" && (
            <PrimaryAction
              disabled={
                !draft.ready ||
                !active.isSuccess ||
                preview.refused.size > 0 ||
                preview.placedMoves.size === 0
              }
              onClick={() => {
                setError(undefined);
                setLatest(undefined);
                setConfirm(true);
                void checkBeforeAdopting();
              }}
            >
              {t("assist:adopt")}
            </PrimaryAction>
          )
        }
      />
      {confirm && !id && (
        <ConfirmDialog
          open
          title={t("assist:arrangeConfirm")}
          confirmLabel={
            knownChanges.size > 0 ? t("assist:adoptAnyway") : t("assist:adopt")
          }
          onOpenChange={setConfirm}
          onConfirm={adopt}
          restoreFocus={() => receiptAction.current}
          busy={checking}
          confirmDisabled={
            preview.refused.size > 0 ||
            preview.placedMoves.size === 0 ||
            (error !== undefined && error.code !== "assist.outline_changed")
          }
        >
          <p>
            {t("assist:arrangeEffects", {
              ...counts,
            })}
          </p>
          {error && <Notice tone="warning">{error.message}</Notice>}
          {knownChanges.size > 0 && (
            <Notice tone="warning">
              {t("assist:arrangeChanged")}
              <ul>
                {[...knownChanges].map((nodeId) => (
                  <li key={nodeId} lang={language}>
                    {name(nodeId)}
                  </li>
                ))}
              </ul>
            </Notice>
          )}
          {preview.refused.size > 0 && (
            <Notice tone="warning">{t("assist:arrangeRefused")}</Notice>
          )}
          {preview.refused.size === 0 && preview.placedMoves.size === 0 && (
            <Notice tone="warning">{t("assist:arrangeSelectMove")}</Notice>
          )}
          <p>{t("assist:adoptionUndoHelp")}</p>
        </ConfirmDialog>
      )}
    </>
  );
}
