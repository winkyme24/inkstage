import { useRef, useState } from "react";
import type { ReactNode } from "react";
import { useQueries } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { QuietAction } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field, GrowingTextarea } from "../../shared/Fields";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import type { AdoptionNode, NodeIndex } from "./adoption-data";
import { assistCardKeys } from "./keys";
import { ChooseCards } from "./StartTool";
import styles from "./Adoption.module.css";

export type DraftNode = {
  key: string;
  title: string;
  body: string;
  purpose: string;
  state: AdoptionNode["state"];
  pinned: boolean;
  cards: (CardPickerSelection | { id: string })[];
  names: string[];
  children: DraftNode[];
};

export function draftNodes(
  nodes: AdoptionNode[],
  index: NodeIndex,
  path = "",
): DraftNode[] {
  const cards = new Map(
    [...index.values()].flatMap(({ entities }) =>
      (entities ?? []).map((entity) => [entity.id, entity] as const),
    ),
  );
  function prepare(items: AdoptionNode[], prefix: string): DraftNode[] {
    return items.map((node, position) => {
      const key = prefix + position;
      return {
        key,
        title: node.title,
        body: node.body ?? "",
        purpose: node.purpose ?? "",
        state: node.state,
        pinned: node.pinned ?? false,
        names: node.entity_names ?? [],
        cards: (node.entity_ids ?? []).map<DraftNode["cards"][number]>((id) => {
          const record = cards.get(id);
          if (!record) return { id };
          return "missing" in record
            ? { id, missing: true }
            : { id, name: record.name, kind: record.kind };
        }),
        children: prepare(node.children ?? [], key + "."),
      };
    });
  }
  return prepare(nodes, path);
}

export function adoptionNodes(nodes: DraftNode[]): AdoptionNode[] {
  return nodes.map(
    ({ title, body, purpose, state, pinned, cards, children }) => ({
      title: title.trim(),
      body: body || null,
      purpose: purpose || null,
      state,
      pinned,
      entity_ids: cards.map(({ id }) => id),
      children: adoptionNodes(children),
    }),
  );
}

export function nodeCount(nodes: DraftNode[]): number {
  return nodes.reduce((count, node) => count + 1 + nodeCount(node.children), 0);
}

export function draftOutlineText(nodes: DraftNode[], depth = 1): string {
  return nodes
    .map(({ title, body, purpose, children }) =>
      [
        "#".repeat(depth) + " " + title,
        body,
        purpose,
        draftOutlineText(children, depth + 1),
      ]
        .filter(Boolean)
        .join("\n\n"),
    )
    .join("\n\n");
}

export function validNodes(nodes: DraftNode[]): boolean {
  return nodes.every(
    ({ title, body, purpose, children }) =>
      Boolean(title.trim()) &&
      Array.from(title.trim()).length <= 200 &&
      Array.from(body).length <= 4_000 &&
      Array.from(purpose).length <= 1_000 &&
      validNodes(children),
  );
}

export function AdoptNodes({
  nodes,
  originals,
  projectId,
  language,
  figureName,
  change,
}: {
  nodes: DraftNode[];
  originals: DraftNode[];
  projectId: string;
  language: string;
  figureName?: string;
  change: (nodes: DraftNode[]) => void;
}) {
  const { t } = useTranslation();
  const [removing, setRemoving] = useState<{
    node: DraftNode;
    position: number;
  }>();
  const [removed, setRemoved] = useState<{
    node: DraftNode;
    position: number;
  }>();
  const restore = useRef<HTMLButtonElement>(null);
  const removedInDialog = useRef(false);
  function move(position: number, to: number) {
    const updated = [...nodes];
    const item = updated[position];
    if (!item) return;
    updated.splice(position, 1);
    updated.splice(to, 0, item);
    change(updated);
  }
  return (
    <>
      <ol className={styles.nodes}>
        {nodes.map((node, position) => {
          const original = originals.find(({ key }) => key === node.key);
          const changed =
            !!original &&
            (original.title !== node.title ||
              original.body !== node.body ||
              original.purpose !== node.purpose ||
              original.state !== node.state ||
              original.pinned !== node.pinned ||
              original.cards.map(({ id }) => id).join() !==
                node.cards.map(({ id }) => id).join());
          function update(fields: Partial<DraftNode>) {
            change(
              nodes.map((entry) =>
                entry.key === node.key ? { ...node, ...fields } : entry,
              ),
            );
          }
          return (
            <li key={node.key} className={styles.node}>
              <span aria-hidden="true" className={styles.number}>
                {String(position + 1).padStart(2, "0")}
              </span>
              <div className={styles.nodeContent}>
                <NodeFields
                  node={node}
                  language={language}
                  changed={changed}
                  projectId={projectId}
                  figureName={figureName}
                  update={update}
                >
                  <div className={styles.nodeActions}>
                    {position > 0 && (
                      <QuietAction onClick={() => move(position, position - 1)}>
                        {t("assist:moveNodeUp")}
                      </QuietAction>
                    )}
                    {position < nodes.length - 1 && (
                      <QuietAction onClick={() => move(position, position + 1)}>
                        {t("assist:moveNodeDown")}
                      </QuietAction>
                    )}
                    <QuietAction
                      destructive
                      onClick={() => {
                        removedInDialog.current = false;
                        setRemoving({ node, position });
                      }}
                    >
                      {t("assist:removeDraftNode")}
                    </QuietAction>
                  </div>
                </NodeFields>
                {node.children.length > 0 && (
                  <AdoptNodes
                    nodes={node.children}
                    originals={original?.children ?? []}
                    projectId={projectId}
                    language={language}
                    figureName={figureName}
                    change={(children) => update({ children })}
                  />
                )}
              </div>
            </li>
          );
        })}
      </ol>
      {removed && (
        <QuietAction
          ref={restore}
          onClick={() => {
            const next = [...nodes];
            next.splice(removed.position, 0, removed.node);
            change(next);
            setRemoved(undefined);
          }}
        >
          {t("assist:restoreDraftNode", { title: removed.node.title })}
        </QuietAction>
      )}
      {removing && (
        <ConfirmDialog
          open
          destructive
          title={t("assist:removeDraftNode")}
          description={t("assist:removeDraftCount", {
            title: removing.node.title,
            count: nodeCount([removing.node]),
          })}
          confirmLabel={t("assist:removeDraftNode")}
          restoreFocus={() =>
            removedInDialog.current ? restore.current : undefined
          }
          onOpenChange={(open) => {
            if (!open) setRemoving(undefined);
          }}
          onConfirm={() => {
            removedInDialog.current = true;
            change(nodes.filter(({ key }) => key !== removing.node.key));
            setRemoved(removing);
            setRemoving(undefined);
          }}
        />
      )}
    </>
  );
}

function NodeFields({
  node,
  language,
  changed,
  projectId,
  figureName,
  update,
  children,
}: {
  node: DraftNode;
  language: string;
  changed: boolean;
  projectId: string;
  figureName?: string;
  update: (fields: Partial<DraftNode>) => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [cardsOpen, setCardsOpen] = useState(false);
  const figureLinked = node.cards.some(({ id }) => id === "new:0");
  const regularCards = figureName
    ? node.cards.filter(({ id }) => id !== "new:0")
    : node.cards;
  const unresolved = regularCards.filter(
    (card) => !("kind" in card) && !("missing" in card),
  );
  const records = useQueries({
    queries: cardsOpen
      ? unresolved.map(({ id }) => ({
          queryKey: assistCardKeys.detail(projectId, id),
          retry: false,
          queryFn: async ({
            signal,
          }: {
            signal: AbortSignal;
          }): Promise<CardPickerSelection> => {
            try {
              const { data } = await api.GET(
                "/api/projects/{project_id}/entities/{entity_id}",
                {
                  params: { path: { project_id: projectId, entity_id: id } },
                  signal,
                },
              );
              if (data) return { id, kind: data.kind, name: data.name };
            } catch (failure) {
              if (!(failure instanceof ApiError && failure.status === 404))
                throw failure;
            }
            return { id, missing: true };
          },
        }))
      : [],
  });
  const loadError = records.find(({ isError }) => isError);
  const selected = regularCards.flatMap<CardPickerSelection>((card) => {
    if ("kind" in card || "missing" in card)
      return [card as CardPickerSelection];
    const record = records[unresolved.indexOf(card)]?.data;
    return record ? [record] : [];
  });
  return (
    <>
      <div className={styles.nodeHeading}>
        <input
          aria-label={t("assist:draftNodeTitle")}
          lang={language}
          value={node.title}
          onChange={(event) => update({ title: event.target.value })}
        />
        <select
          aria-label={t("assist:draftNodeState")}
          value={node.state}
          onChange={(event) => {
            const state = event.target.value;
            if (state === "rough" || state === "fixed" || state === "open")
              update({ state });
          }}
        >
          <option value="rough">{t("common:codes.State.rough")}</option>
          <option value="fixed">{t("common:codes.State.fixed")}</option>
          <option value="open">{t("common:codes.State.open")}</option>
        </select>
      </div>
      <Field
        label={t("assist:draftNodeBody", { title: node.title })}
        className={styles.nodeBody}
        variant="compact"
        control={(props) => (
          <GrowingTextarea
            {...props}
            data-edited={changed || undefined}
            lang={language}
            variant="compact"
            rows={node.body ? 2 : 1}
            placeholder={t("assist:titleOnly")}
            value={node.body}
            onChange={(body) => update({ body })}
          />
        )}
      />
      <details className={styles.nodeDetails}>
        <summary>
          <span className={styles.edited}>
            {changed && (
              <>
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="m4 20 4-.8L20 7l-3-3L5 16zM14.5 6.5l3 3" />
                </svg>
                {t("assist:draftNodeEdited")}
              </>
            )}
          </span>
          <span>
            <span className={styles.detailsArrow} aria-hidden="true">
              ▸
            </span>
            <span>{t("assist:draftNodeDetails")}</span>
          </span>
        </summary>
        <Field
          label={t("assist:purpose")}
          variant="compact"
          control={(props) => (
            <textarea
              {...props}
              rows={2}
              lang={language}
              value={node.purpose}
              onChange={(event) => update({ purpose: event.target.value })}
            />
          )}
        />
        <div className={styles.nodeActions}>
          <label>
            <input
              type="checkbox"
              checked={node.pinned}
              onChange={(event) => update({ pinned: event.target.checked })}
            />{" "}
            {t("assist:draftNodePin")}
          </label>
        </div>
        {node.names.length > 0 && (
          <p>
            {t("assist:suggestedCardNames", { names: node.names.join("、") })}
          </p>
        )}
        <details onToggle={(event) => setCardsOpen(event.currentTarget.open)}>
          <summary>{t("assist:cards")}</summary>
          {figureName && (
            <label>
              <input
                type="checkbox"
                checked={figureLinked}
                onChange={(event) =>
                  update({
                    cards: event.target.checked
                      ? [{ id: "new:0" }, ...regularCards]
                      : regularCards,
                  })
                }
              />{" "}
              {t("assist:figureNodeCard", { title: figureName })}
            </label>
          )}
          {cardsOpen &&
            (loadError ? (
              <ErrorState
                message={loadError.error?.message ?? t("errors:unexpected")}
                retry={() => void loadError.refetch()}
              />
            ) : records.some(({ isPending }) => isPending) ? (
              <LoadingState />
            ) : (
              <ChooseCards
                projectId={projectId}
                selected={selected}
                change={(cards) =>
                  update({
                    cards:
                      figureLinked && figureName
                        ? [{ id: "new:0" }, ...cards]
                        : cards,
                  })
                }
              />
            ))}
        </details>
        {children}
      </details>
    </>
  );
}
