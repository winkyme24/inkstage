import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Pagination } from "../../shared/Collection";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { outlineKeys } from "../outline/keys";
import type { OutlineData } from "../outline/outline-data";
import { compareOrdering, moveKey } from "./arrangement";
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
}: {
  projectId: string;
  run: Run;
  item: Item;
  index: NodeIndex;
  language: string;
  openAdoption: (id: string) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const account = useSignedInUser();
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
  const moves = useMemo(
    () => proposals.filter((move) => !omitted?.includes(moveKey(move))),
    [proposals, omitted],
  );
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
  const [receipt, setReceipt] = useState<{ id: string; readAt: number }>();
  const [confirm, setConfirm] = useState(false);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [latest, setLatest] = useState<NodeIndex>();
  const live = confirm && latest ? latest : index;
  const preview = useMemo(
    () => compareOrdering(live, moves, run.manifest),
    [live, moves, run.manifest],
  );
  const id =
    active.data?.[0]?.id ??
    (active.dataUpdatedAt <= (receipt?.readAt ?? 0) ? receipt?.id : undefined);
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

  async function readOutline() {
    setChecking(true);
    try {
      await cache.refetchQueries(
        { queryKey: outlineKeys.tree(projectId), exact: true },
        { throwOnError: true },
      );
      const updated = cache.getQueryData<OutlineData>(
        outlineKeys.tree(projectId),
      );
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
            body: { moves, accept_changes: knownChanges.size > 0 },
          },
        );
        adoptedId = data?.adoption.id;
        if (!adoptedId)
          throw new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      });
      if (!adoptedId) return false as const;
      setReceipt({ id: adoptedId, readAt: Date.now() });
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
        setReceipt({ id: issue.params.adoption_id, readAt: Date.now() });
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
        await readOutline();
      if (issue.status === 0) {
        const refreshed = await active.refetch();
        if (refreshed.data?.[0]) {
          setConfirm(false);
          void refreshAdoption(cache, projectId);
        }
      }
      return false as const;
    }
  }

  const counts = moves.reduce(
    (total, move) => total + Number("gap" in move),
    0,
  );
  return (
    <>
      {id ? (
        <Notice
          tone="success"
          action={
            <QuietAction onClick={() => openAdoption(id)}>
              {t("assist:undoReview")}
            </QuietAction>
          }
        >
          {t("assist:optionAdopted")}
        </Notice>
      ) : (
        <>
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
                        {move && "gap" in move && (
                          <span> · {t("assist:proposedGap")}</span>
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
          <section className={styles.section}>
            <h3>{t("assist:ordering")}</h3>
            <PagedRows
              rows={proposals}
              row={(move) => {
                const key = moveKey(move);
                const title = "gap" in move ? move.title : name(key);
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
                      {move.after_id
                        ? t("assist:after", { title: name(move.after_id) })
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
        <Notice tone="warning">{active.error.message}</Notice>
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
                !draft.ready || !active.isSuccess || preview.refused.size > 0
              }
              onClick={() => {
                setError(undefined);
                setLatest(undefined);
                setConfirm(true);
                void readOutline();
              }}
            >
              {t("assist:adopt")}
            </PrimaryAction>
          )
        }
      />
      {confirm && (
        <ConfirmDialog
          open
          title={t("assist:arrangeConfirm")}
          confirmLabel={
            knownChanges.size > 0 ? t("assist:adoptAnyway") : t("assist:adopt")
          }
          onOpenChange={setConfirm}
          onConfirm={adopt}
          busy={checking}
          confirmDisabled={
            preview.refused.size > 0 ||
            (error !== undefined && error.code !== "assist.outline_changed")
          }
        >
          <p>
            {t("assist:arrangeEffects", {
              pieces: moves.length - counts,
              gaps: counts,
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
          <p>{t("assist:adoptionUndoHelp")}</p>
        </ConfirmDialog>
      )}
    </>
  );
}
