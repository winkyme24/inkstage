import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { outlineKeys } from "../outline/keys";
import type { OutlineData, TreeNode } from "../outline/outline-data";
import { useSignedInUser } from "../../shell/user-context";
import {
  AdoptNodes,
  adoptionNodes,
  draftNodes,
  draftOutlineText,
  nodeCount,
  validNodes,
} from "./AdoptNodes";
import type { DraftNode } from "./AdoptNodes";
import { adoptionLanding, refreshAdoption } from "./adoption-data";
import type { AdoptionNode, Landing, NodeIndex } from "./adoption-data";
import { ItemControls } from "./ItemControls";
import { FigureCardEditor, useFigureMatches } from "./FigureCardEditor";
import type { FigureCardDraft, FigureTie } from "./FigureCardEditor";
import { adoptionKeys } from "./keys";
import { runPath } from "./queries";
import type { Item, Run } from "./queries";
import { outlineIndex, selectionFromRun } from "./selectionContext";
import { useHelpDraft } from "./useHelpDraft";
import styles from "./Adoption.module.css";

function Placement({
  landing,
  language,
}: {
  landing: Landing;
  language: string;
}) {
  const { t } = useTranslation();
  if ("unplaced" in landing) return <p>{t("assist:figureUnplaced")}</p>;
  if ("gap" in landing)
    return (
      <p lang={language}>
        {t("assist:replaceGap", { title: landing.gap.title })}
      </p>
    );
  const { parent, after, before } = landing;
  return (
    <div>
      <p lang={language}>
        {parent
          ? t("assist:insertUnder", { title: parent.title })
          : t("assist:topLevel")}
        {" · "}
        {after && before
          ? t("assist:insertBetween", {
              after: after.title,
              before: before.title,
            })
          : after
            ? t("assist:insertAfter", { title: after.title })
            : before
              ? t("assist:insertBefore", { title: before.title })
              : t("assist:insertFirst")}
      </p>
    </div>
  );
}

type Options = {
  projectId: string;
  run: Run;
  item: Item;
  title: string;
  original: AdoptionNode[];
  index: NodeIndex;
  language: string;
  readOnly: ReactNode;
  reasons?: ReactNode;
  openAdoption: (id: string) => void;
  figureCard?: FigureCardDraft;
  figureTies?: FigureTie[];
};

type AdoptionDraft = {
  nodes: DraftNode[];
  fixAnchor: boolean;
  figureCard: string;
  existingCardId: string | null;
};
type Receipt = { id: string; nodes?: TreeNode[]; elsewhere?: boolean };

function WrittenNodes({
  nodes,
  language,
}: {
  nodes: DraftNode[];
  language: string;
}) {
  const { t } = useTranslation();
  return (
    <ol className={styles.nodes}>
      {nodes.map((node) => (
        <li key={node.key}>
          <div className={styles.writtenHeading}>
            <strong lang={language}>{node.title}</strong>
            <span>{t(`common:codes.State.${node.state}`)}</span>
          </div>
          <p
            lang={node.body ? language : undefined}
            className={node.body ? styles.writtenText : styles.emptyBody}
          >
            {node.body || t("assist:titleOnly")}
          </p>
          {node.children.length > 0 && (
            <WrittenNodes nodes={node.children} language={language} />
          )}
        </li>
      ))}
    </ol>
  );
}

export function AdoptOption(props: Options) {
  const { t } = useTranslation();
  const api = useApi();
  const { projectId, item, run, index, readOnly, openAdoption } = props;
  const user = useSignedInUser();
  const draft = useHelpDraft<AdoptionDraft>(
    {
      accountId: user.id,
      projectId,
      resource: "assist-adoption",
      resourceId: run.id + ":" + item.id,
    },
    props.title,
  );
  const [accepted, setAccepted] = useState<Receipt & { at: number }>();
  const receiptFocus = useRef<HTMLButtonElement>(null);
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
  const entry =
    active.data?.[0]?.id ??
    (accepted && active.dataUpdatedAt <= accepted.at ? accepted.id : undefined);
  const localCard = draft.fields.figureCard
    ? figureFromDraft(draft.fields.figureCard, props.figureCard)
    : undefined;
  const cardDraft = localCard && (
    <FigureCardEditor
      card={localCard}
      projectId={projectId}
      ties={props.figureTies}
      language={props.language}
      readOnly
    />
  );
  const receipt = accepted?.id === entry ? accepted : undefined;
  const written = useQuery({
    queryKey: outlineKeys.contents(projectId),
    enabled: Boolean(entry && !receipt?.nodes),
    retry: false,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(
        "/api/projects/{project_id}/outline/nodes",
        {
          params: { path: { project_id: projectId }, query: { bodies: true } },
          signal,
        },
      );
      if (!data || Array.isArray(data)) throw new Error("Missing outline");
      return data;
    },
  });
  const receiptId = receipt?.id;
  useEffect(() => {
    if (receiptId) receiptFocus.current?.focus();
  }, [receiptId]);
  let readOnlyBody: ReactNode;
  if (entry && draft.ready) {
    const all = written.data ? outlineIndex(written.data) : undefined;
    const saved =
      receipt?.nodes ??
      (all
        ? [...all.values()].filter(
            ({ origin_item_id, parent_id }) =>
              origin_item_id === item.id &&
              (!parent_id || all.get(parent_id)?.origin_item_id !== item.id),
          )
        : undefined);
    const actual = saved ? draftNodes(saved, index) : undefined;
    const local = draft.fields.nodes;
    const original = draftNodes(props.original, index);
    const comparison = local ?? original;
    const different =
      Boolean(local || receipt?.elsewhere) &&
      Boolean(actual?.length) &&
      draftOutlineText(comparison) !== draftOutlineText(actual ?? []);
    const displayed = different
      ? comparison
      : (local ?? actual ?? (receipt?.elsewhere ? original : undefined));
    readOnlyBody = (
      <>
        <Notice
          tone={
            local || localCard || receipt?.elsewhere ? "warning" : "success"
          }
          action={
            <QuietAction ref={receiptFocus} onClick={() => openAdoption(entry)}>
              {t("assist:undoReview")}
            </QuietAction>
          }
        >
          {different
            ? local
              ? t("assist:adoptedOtherText")
              : t("assist:adoptedOtherOriginal")
            : receipt?.elsewhere
              ? local
                ? t("assist:adoptedElsewhere")
                : actual
                  ? t("assist:adoptedElsewhereWritten")
                  : t("assist:adoptedElsewhereOriginal")
              : local || localCard
                ? t("assist:adoptedDraftKept")
                : t("assist:optionAdopted")}
        </Notice>
        {displayed && (
          <WrittenNodes nodes={displayed} language={props.language} />
        )}
        {cardDraft}
        {draft.other && (
          <QuietAction onClick={draft.recover}>
            {t("assist:recover")}
          </QuietAction>
        )}
        {!local && !actual && written.isFetching && <LoadingState />}
        {!local && written.error && (
          <ErrorState
            message={
              written.error instanceof ApiError
                ? written.error.message
                : t("errors:unexpected")
            }
            retry={() => void written.refetch()}
          />
        )}
      </>
    );
  } else if (active.isPending || !draft.ready) {
    readOnlyBody = (
      <>
        {readOnly}
        {cardDraft}
        <LoadingState />
      </>
    );
  } else if (active.error && !active.data) {
    readOnlyBody = (
      <>
        {draft.fields.nodes ? (
          <WrittenNodes nodes={draft.fields.nodes} language={props.language} />
        ) : (
          readOnly
        )}
        <ErrorState
          message={active.error.message}
          retry={() => void active.refetch()}
        />
        {cardDraft}
      </>
    );
  } else if (
    !props.original.length ||
    (run.tool === "enrich_cast" && !props.figureCard) ||
    (!adoptionLanding(run, index, false) && !draft.changed && !draft.other)
  )
    readOnlyBody = (
      <>
        {readOnly}
        <p>
          {selectionFromRun(run.anchor).kind === "outline"
            ? t("assist:optionNoLanding")
            : t("assist:placeUnavailable")}
        </p>
      </>
    );
  return (
    <AdoptionEditor
      {...props}
      item={entry ? { ...item, adoption_id: entry } : item}
      draft={draft}
      cardDraft={cardDraft}
      readOnlyBody={readOnlyBody}
      restoreFocus={() => receiptFocus.current}
      complete={(receipt) =>
        setAccepted({ ...receipt, at: active.dataUpdatedAt })
      }
    />
  );
}

function AdoptionEditor({
  projectId,
  run,
  item,
  title,
  original,
  index,
  language,
  reasons,
  figureCard,
  figureTies,
  cardDraft,
  readOnlyBody,
  draft,
  restoreFocus,
  complete,
}: Options & {
  draft: ReturnType<typeof useHelpDraft<AdoptionDraft>>;
  cardDraft?: ReactNode;
  readOnlyBody?: ReactNode;
  restoreFocus: () => HTMLElement | null;
  complete: (receipt: Receipt) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const baseline = useMemo(
    () => draftNodes(original, index),
    [original, index],
  );
  const nodes = draft.fields.nodes ?? baseline;
  const fixAnchor = draft.fields.fixAnchor ?? false;
  const count = nodeCount(nodes);
  const [freshIndex, setFreshIndex] = useState<NodeIndex>();
  const [checking, setChecking] = useState(false);
  const landing = adoptionLanding(run, freshIndex ?? index, fixAnchor);
  const [confirm, setConfirm] = useState(false);
  const [approve, setApprove] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const [error, setError] = useState<ApiError>();
  const card = figureFromDraft(draft.fields.figureCard, figureCard);
  const chosen = draft.fields.existingCardId ?? undefined;
  const refusedCards =
    error?.code === "assist.figure_card_exists" &&
    Array.isArray(error.params.card_ids)
      ? error.params.card_ids.filter(
          (id): id is string => typeof id === "string",
        )
      : [];
  const editing = !readOnlyBody;
  const matches = useFigureMatches(
    projectId,
    editing ? card : undefined,
    refusedCards,
  );
  const existing = matches.data?.find(({ id }) => chosen === id);
  const cardBlocked = Boolean(
    card &&
    (!card.name.trim() ||
      !matches.isSuccess ||
      (matches.data.length > 0 && !existing)),
  );
  const [before, setBefore] = useState(index);
  const changed = error?.code === "assist.outline_changed";
  const blocked =
    error?.code === "assist.anchor_changed" ||
    error?.code === "assist.not_adoptable";
  const valid = count > 0 && count <= 500 && validNodes(nodes);

  async function openConfirmation() {
    setError(undefined);
    setChecking(true);
    setConfirm(true);
    try {
      await cache.refetchQueries(
        { queryKey: outlineKeys.tree(projectId), exact: true },
        { throwOnError: true },
      );
      const latest = cache.getQueryData<OutlineData>(
        outlineKeys.tree(projectId),
      );
      if (latest) setFreshIndex(outlineIndex(latest));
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

  function closeConfirmation(open: boolean) {
    setConfirm(open);
    if (!open) setFreshIndex(undefined);
  }

  async function adopt(anyway: boolean) {
    if (blocked || !landing || !valid || cardBlocked) return false as const;
    setBefore(index);
    try {
      let receipt: Receipt | undefined;
      await draft.save(async (fields) => {
        const { data } = await api.POST(
          "/api/projects/{project_id}/assist/runs/{run_id}/items/{item_id}/adopt",
          {
            params: {
              path: { ...runPath(projectId, run.id), item_id: item.id },
            },
            body: {
              nodes: adoptionNodes(fields.nodes ?? baseline),
              fix_anchor: fields.fixAnchor ?? false,
              accept_changes: anyway,
              ...(card
                ? existing
                  ? { existing_card_id: existing.id }
                  : { cards: [card] }
                : {}),
            },
          },
        );
        if (!data?.adoption.id)
          throw new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
        receipt = { id: data.adoption.id, nodes: data.nodes };
      });
      if (!receipt) return false as const;
      setApprove(false);
      setConfirm(false);
      complete(receipt);
      void refreshAdoption(cache, projectId);
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === "AbortError")
        return false as const;
      const issue =
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      setError(issue);
      if (issue.code === "assist.outline_changed" && !anyway) {
        setChecking(true);
        await refreshAdoption(cache, projectId);
        const latest = cache.getQueryData<OutlineData>(
          outlineKeys.tree(projectId),
        );
        if (latest) setFreshIndex(outlineIndex(latest));
        setChecking(false);
        setApprove(true);
        return false as const;
      }
      if (
        issue.code === "assist.already_adopted" &&
        typeof issue.params.adoption_id === "string"
      ) {
        setConfirm(false);
        setApprove(false);
        complete({ id: issue.params.adoption_id, elsewhere: true });
      }
      void refreshAdoption(cache, projectId);
      return false as const;
    }
  }

  const issueContent = error && (
    <>
      {error.message}
      {blocked && <p>{t("assist:adoptionAnchorHelp")}</p>}
      {changed && (
        <ChangedOutline error={error} current={index} previous={before} />
      )}
    </>
  );
  const issue = issueContent && <Notice tone="warning">{issueContent}</Notice>;
  return (
    <>
      {readOnlyBody ?? (
        <>
          <div className={styles.columns}>
            <section>
              <h3 className={styles.heading}>
                {t("assist:writingNodes", { count })}
              </h3>
              {landing ? (
                <Placement landing={landing} language={language} />
              ) : (
                <p>{t("assist:placeUnavailable")}</p>
              )}
              <fieldset className={styles.editor} disabled={!draft.ready}>
                <AdoptNodes
                  nodes={nodes}
                  originals={baseline}
                  projectId={projectId}
                  language={language}
                  figureName={existing?.name ?? card?.name}
                  change={(nodes) => draft.change({ nodes })}
                />
                {selectionFromRun(run.anchor).kind === "node" && (
                  <label>
                    <input
                      type="checkbox"
                      checked={fixAnchor}
                      onChange={(event) =>
                        draft.change({ fixAnchor: event.target.checked })
                      }
                    />{" "}
                    {t("assist:fixAnchor")}
                  </label>
                )}
              </fieldset>
              {draft.other && (
                <p>
                  {t("assist:otherDraft")}{" "}
                  <QuietAction onClick={draft.recover}>
                    {t("assist:recover")}
                  </QuietAction>
                </p>
              )}
              {!draft.stored && (
                <Notice tone="warning">{t("assist:storageFailed")}</Notice>
              )}
              {blocked && (
                <Notice tone="warning">{t("assist:adoptionAnchorHelp")}</Notice>
              )}
              {!valid && <p>{t("assist:invalidAdoptionDraft")}</p>}
            </section>
            {reasons}
          </div>
          {cardDraft}
        </>
      )}
      <ItemControls
        projectId={projectId}
        item={item}
        title={title}
        ideaText={ideaText(item, title, draft.fields.nodes, card)}
        trailing={
          editing && (
            <div className={styles.adoptActions}>
              {draft.changed && (
                <QuietAction onClick={() => setDiscarding(true)}>
                  {t("assist:discard")}
                </QuietAction>
              )}
              <span>{t("assist:adoptionUndoHelp")}</span>
              <PrimaryAction
                className={styles.adoptButton}
                disabled={!draft.ready || !valid || !landing || blocked}
                onClick={() => void openConfirmation()}
              >
                <span aria-hidden="true">✓</span>
                {t("assist:adopt")}
              </PrimaryAction>
            </div>
          )
        }
      />
      {editing && confirm && (
        <ConfirmDialog
          open
          wide={Boolean(card)}
          scrollBody={Boolean(card)}
          beforeConfirm={
            card ? (
              <span className={styles.figureUndo}>
                {t("assist:adoptionUndoHelp")}
              </span>
            ) : undefined
          }
          title={t("assist:confirmAdoption")}
          confirmLabel={t("assist:adopt")}
          onOpenChange={closeConfirmation}
          restoreFocus={restoreFocus}
          busy={checking}
          confirmDisabled={
            !landing || blocked || cardBlocked || error?.code === "unexpected"
          }
          onConfirm={() => adopt(false)}
        >
          <div className={card ? styles.figureColumns : undefined}>
            {card && (
              <div>
                <FigureCardEditor
                  card={card}
                  projectId={projectId}
                  ties={figureTies}
                  existing={existing?.id}
                  matches={matches.data ?? []}
                  choose={(id) => draft.change({ existingCardId: id ?? null })}
                  change={(figureCard) => {
                    if (error?.code === "assist.figure_card_exists")
                      setError(undefined);
                    draft.change({
                      figureCard: JSON.stringify(figureCard),
                      existingCardId: null,
                    });
                  }}
                  language={language}
                />
                {matches.error && (
                  <ErrorState
                    message={matches.error.message}
                    retry={() => void matches.refetch()}
                  />
                )}
              </div>
            )}
            <section>
              {card ? (
                <h3 className={styles.heading}>
                  {t("assist:writingNodes", { count })}
                </h3>
              ) : (
                <p>{t("assist:writingNodes", { count })}</p>
              )}
              {landing ? (
                <Placement landing={landing} language={language} />
              ) : (
                <p>{t("assist:placeUnavailable")}</p>
              )}
              {card && (
                <ol>
                  {nodes.map((node) => (
                    <li key={node.key} lang={language}>
                      {node.title}
                    </li>
                  ))}
                </ol>
              )}
              {card && issueContent && (
                <div role="alert" className={styles.figureConflict}>
                  {issueContent}
                </div>
              )}
            </section>
          </div>
          {fixAnchor && <p>{t("assist:confirmFixAnchor")}</p>}
          {!card && issue}
          {!card && <p>{t("assist:adoptionUndoHelp")}</p>}
          {approve && (
            <ConfirmDialog
              open
              title={t("assist:adoptAnyway")}
              confirmLabel={t("assist:adopt")}
              confirmDisabled={!landing || blocked || cardBlocked}
              onOpenChange={setApprove}
              restoreFocus={restoreFocus}
              onConfirm={() => adopt(true)}
            >
              {issue}
              <p>{t("assist:writingNodes", { count })}</p>
              {landing ? (
                <Placement landing={landing} language={language} />
              ) : (
                <p>{t("assist:placeUnavailable")}</p>
              )}
              {fixAnchor && <p>{t("assist:confirmFixAnchor")}</p>}
            </ConfirmDialog>
          )}
        </ConfirmDialog>
      )}
      {editing && discarding && (
        <ConfirmDialog
          open
          destructive
          title={t("assist:discard")}
          description={t("assist:discardHelp")}
          confirmLabel={t("assist:discard")}
          onOpenChange={setDiscarding}
          onConfirm={() => {
            draft.discard();
            setDiscarding(false);
          }}
        />
      )}
    </>
  );
}

function figureFromDraft(serialized?: string, proposal?: FigureCardDraft) {
  if (!serialized || !proposal) return proposal;
  try {
    const stored = JSON.parse(serialized) as FigureCardDraft | null;
    if (stored?.kind !== proposal.kind || typeof stored.name !== "string")
      return proposal;
    return {
      ...stored,
      data: {
        ...stored.data,
        ...(proposal.kind === "character"
          ? { relations: proposal.data?.relations ?? [] }
          : {}),
      },
    };
  } catch {
    return proposal;
  }
}

function ideaText(
  item: Item,
  title: string,
  nodes?: DraftNode[],
  card?: FigureCardDraft,
) {
  if (!card) return nodes ? draftOutlineText(nodes) : undefined;
  const { persona, true_self, ...other } = card.data ?? {};
  const values = (group: unknown) =>
    group && typeof group === "object" ? Object.values(group) : [];
  return [
    ...new Set(
      [
        card.name,
        card.summary,
        ...values(persona),
        ...values(true_self),
        ...Object.entries(other).flatMap(([key, value]) =>
          key === "relations" ? [] : [value],
        ),
        nodes ? draftOutlineText(nodes) : title,
        item.content.holds_because,
      ].filter(
        (value): value is string =>
          typeof value === "string" && Boolean(value.trim()),
      ),
    ),
  ].join("\n\n");
}

function ChangedOutline({
  error,
  current,
  previous,
}: {
  error: ApiError;
  current: NodeIndex;
  previous: NodeIndex;
}) {
  const { t } = useTranslation();
  const lists = [
    [t("assist:changedNodes"), error.params.changed],
    [t("assist:addedNodes"), error.params.added],
    [t("assist:removedNodes"), error.params.removed],
  ] as const;
  return lists.map(
    ([label, ids]) =>
      Array.isArray(ids) &&
      ids.length > 0 && (
        <div key={label}>
          <strong>{label}</strong>
          <ul>
            {ids.map(
              (id) =>
                typeof id === "string" && (
                  <li key={id}>
                    {current.get(id)?.title ??
                      previous.get(id)?.title ??
                      t("assist:unknownEffect")}
                  </li>
                ),
            )}
          </ul>
        </div>
      ),
  );
}
