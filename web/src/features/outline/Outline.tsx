import {
  cacheVersionedRecord,
  keepNewestRevision,
} from "../../shared/record-cache";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ActionMenu } from "../../shared/ActionMenu";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import {
  CardStamp,
  CoverSwitch,
  FoldingDetails,
} from "../../shared/VisualPieces";
import { getDraftStore } from "../../shared/draft-store";
import type { Draft, DraftStore } from "../../shared/draft-store";
import type { DraftSaveResult } from "../../shared/useDraftedRecord";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { HelpWorkspace } from "../assist/HelpWorkspace";
import { useRun, useToolCatalogue } from "../assist/queries";
import { selectionFromRun } from "../assist/selectionContext";
import { ImportedProjectNotice } from "../projects/public";
import { CreateNodeDialog } from "./CreateNodeDialog";
import { NodeEditor } from "./NodeEditor";
import { WrittenAs } from "../scenes/public";
import { OutlineTree, rowId } from "./OutlineTree";
import type { EditTarget } from "./OutlineTree";
import { outlineKeys } from "./keys";
import {
  loadNode,
  moveNode,
  nodeResource,
  nodeScope,
  patchNode,
  pathFor,
  states,
} from "./outline-data";
import type { Editable, NodeDetail, TreeNode } from "./outline-data";
import { OutlineTrash } from "./OutlineTrash";
import { StructureDialog } from "./StructureDialog";
import type { Operation } from "./StructureDialog";
import {
  depthLimit,
  descendants,
  filterTree,
  indexOutline,
  keyboardMove,
  near,
  originalPlacement,
  structureFailure,
  validStretch,
} from "./structure";
import type { Entry, Filters, MoveDirection, Placement } from "./structure";
import { readOutlineSelection, writeOutlineSelection } from "./selection";
import styles from "./Outline.module.css";

type Position = { collapsed: string[]; node?: string; scroll: number };
const opposite: Record<MoveDirection, MoveDirection> = {
  up: "down",
  down: "up",
  in: "out",
  out: "in",
};

function ancestors(
  nodes: readonly TreeNode[],
  selected: string,
): TreeNode[] | undefined {
  for (const node of nodes) {
    if (node.id === selected) return [];
    const parents = ancestors(node.children, selected);
    if (parents) return [node, ...parents];
  }
}

function positionKey(account: string, project: string) {
  return `inkstage:outline-position:${account}:${project}`;
}

function readPosition(key: string): Position {
  try {
    const raw = sessionStorage.getItem(key);
    if (raw) return JSON.parse(raw) as Position;
  } catch {
    // Readers still get a usable outline if session storage is unavailable.
  }
  return { collapsed: [], scroll: 0 };
}

function savePosition(key: string, position: Position) {
  try {
    sessionStorage.setItem(key, JSON.stringify(position));
  } catch {
    // This is view state, independent of saving a draft.
  }
}

function InvolvedCards({
  node,
  language,
}: {
  node?: NodeDetail;
  language: string;
}) {
  const { t } = useTranslation();
  return (
    <section className={styles.involved}>
      <h2>{t("outline:involved")}</h2>
      {node?.entities?.length ? (
        <ul className={styles.cards}>
          {node.entities.map((entity) => (
            <li key={entity.id}>
              {"missing" in entity ? (
                <p>{t("outline:missingCard")}</p>
              ) : (
                <>
                  <CardStamp>{Array.from(entity.name)[0]}</CardStamp>
                  <div>
                    <strong lang={language}>{entity.name}</strong>
                    <div>{t(`common:codes.EntityKind.${entity.kind}`)}</div>
                  </div>
                </>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p>{t("outline:noCards")}</p>
      )}
    </section>
  );
}

export function Outline() {
  const { t } = useTranslation();
  const project = useProject();
  const account = useSignedInUser();
  const api = useApi();
  const cache = useQueryClient();
  const [params, setParams] = useSearchParams();
  const helpOpen = params.has("help") || params.has("run");
  const [helpTreeOpen, setHelpTreeOpen] = useState(false);
  const helpView =
    params.get("run") ?? params.get("tool") ?? params.get("help");
  const previousHelpView = useRef(helpView);
  const helpButton = useRef<HTMLButtonElement>(null);
  const openingHelp = useRef(false);
  const [helpError, setHelpError] = useState<string>();
  const key = positionKey(account.id, project.id);
  const view = useRef(readPosition(key));
  const [closed, setClosed] = useState(() => new Set(view.current.collapsed));
  const [store, setStore] = useState<DraftStore>();
  const [draftIssues, setDraftIssues] = useState<Draft[]>([]);
  const [editIntent, setEditIntent] = useState<{
    id: string;
    target: EditTarget;
  }>();
  const [cover, setCover] = useState(true);
  const [action, setAction] = useState<Operation>();
  const [trash, setTrash] = useState(false);
  const [removed, setRemoved] = useState<TreeNode>();
  const [undoing, setUndoing] = useState(false);
  const [undoError, setUndoError] = useState<string>();
  const [message, setMessage] = useState<string>();
  const [start, setStart] = useState<string>();
  const [showFilters, setShowFilters] = useState(false);
  const [filterInput, setFilterInput] = useState("");
  const filterComposing = useRef(false);
  const [filter, setFilter] = useState<Filters>({
    text: "",
    state: "",
    pinned: false,
  });
  const heading = useRef<HTMLHeadingElement>(null);
  const nextFocus = useRef<string | null | undefined>(undefined);
  const [focusAfterWrite, requestFocus] = useState(0);
  const savedRevisions = useRef(new Map<string, number>());
  const keyboardBusy = useRef(false);
  const keyboardQueue = useRef<{ id: string; direction: MoveDirection }[]>([]);
  const mounted = useRef(false);
  const keyboardUndo = useRef<{
    id: string;
    direction: MoveDirection;
    placement: Placement;
    revision: number;
  }>(undefined);
  const sidebar = useRef<HTMLDivElement>(null);
  const didRestoreScroll = useRef(false);
  async function loadTree(signal: AbortSignal, bodies = false) {
    const { data } = await api.GET("/api/projects/{project_id}/outline/nodes", {
      params: { path: { project_id: project.id }, query: { bodies } },
      signal,
    });
    if (!data || Array.isArray(data))
      throw new ApiError(0, "unexpected", t("errors:unexpected"));
    return data;
  }
  const tree = useQuery({
    queryKey: outlineKeys.tree(project.id),
    queryFn: ({ signal }) => loadTree(signal),
  });
  const first = tree.data?.tree[0]?.id ?? tree.data?.unplaced[0]?.id;
  const index = useMemo(() => indexOutline(tree.data), [tree.data]);
  const remembered = view.current.node;
  const selected =
    params.get("node") ??
    (remembered && index.has(remembered) ? remembered : first);
  const contents = useQuery({
    queryKey: outlineKeys.contents(project.id),
    enabled: Boolean(filter.text.trim()),
    queryFn: ({ signal }) => loadTree(signal, true),
  });
  const textIndex = useMemo(() => indexOutline(contents.data), [contents.data]);
  const filtered = Boolean(filter.text.trim() || filter.state || filter.pinned);
  const placed = useMemo(
    () => filterTree(tree.data?.tree ?? [], filter, textIndex),
    [tree.data, filter, textIndex],
  );
  const unplaced = useMemo(
    () => filterTree(tree.data?.unplaced ?? [], filter, textIndex),
    [tree.data, filter, textIndex],
  );
  const [filterClosed, setFilterClosed] = useState(() => new Set<string>());
  const anchor = readOutlineSelection(params);
  const observedRun = useRun(project.id, params.get("run"), false);
  const marked = observedRun.data
    ? selectionFromRun(observedRun.data.anchor)
    : anchor;
  const interval = new Map<string, "start" | "between" | "end">();
  if (start) interval.set(start, "start");
  if (marked.kind === "span") {
    const from = marked.afterId ? index.get(marked.afterId) : undefined;
    const to = marked.beforeId ? index.get(marked.beforeId) : undefined;
    if (from && to && validStretch(from, to)) {
      from.siblings.slice(from.index, to.index + 1).forEach((entry, offset) => {
        interval.set(
          entry.id,
          offset === 0 ? "start" : entry.id === to.node.id ? "end" : "between",
        );
      });
    }
  }
  const node = useQuery({
    queryKey: outlineKeys.node(project.id, selected ?? ""),
    structuralSharing: keepNewestRevision,
    enabled: Boolean(selected && tree.data),
    queryFn: ({ signal }) => loadNode(api, project.id, selected!, signal),
  });

  useEffect(() => {
    void getDraftStore().then(setStore);
  }, []);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      keyboardQueue.current = [];
    };
  }, []);
  useEffect(() => {
    if (previousHelpView.current === helpView) return;
    previousHelpView.current = helpView;
    if (helpOpen) {
      setHelpTreeOpen(false);
      document.getElementById("assist-heading")?.focus();
    } else helpButton.current?.focus({ preventScroll: true });
  }, [helpOpen, helpView]);
  useEffect(() => {
    if (!store) return;
    function inspect() {
      if (!store) return;
      const unsent = new Map<string, Draft>();
      for (const draft of store.list(account.id)) {
        if (
          draft.tabId === store.tabId &&
          draft.scope.projectId === project.id &&
          draft.scope.resource === nodeResource &&
          !unsent.has(draft.scope.resourceId)
        )
          unsent.set(draft.scope.resourceId, draft);
      }
      setDraftIssues([...unsent.values()]);
    }
    inspect();
    return store.subscribe((event) => {
      const { draft } = event;
      if (
        draft.scope.accountId === account.id &&
        draft.scope.projectId === project.id &&
        draft.scope.resource === nodeResource
      ) {
        if (
          event.kind === "saved" &&
          draft.tabId === store.tabId &&
          event.revision !== undefined
        ) {
          savedRevisions.current.set(draft.scope.resourceId, event.revision);
          void cache.invalidateQueries({
            queryKey: outlineKeys.contents(project.id),
            exact: true,
          });
        }
        inspect();
      }
    });
  }, [account.id, cache, project.id, store]);
  useEffect(() => {
    if (!tree.data || !selected) return;
    view.current.node = selected;
    savePosition(key, view.current);
    if (!helpOpen && !params.has("node")) {
      const next = new URLSearchParams(params);
      next.set("node", selected);
      setParams(next, { replace: true, preventScrollReset: true });
    }
  }, [helpOpen, key, params, selected, setParams, tree.data]);
  useEffect(() => {
    if (tree.data && !didRestoreScroll.current && sidebar.current) {
      sidebar.current.scrollTop = view.current.scroll;
      didRestoreScroll.current = true;
    }
  }, [tree.data]);
  function operationFocus() {
    const id = nextFocus.current;
    nextFocus.current = undefined;
    if (id === undefined) return;
    return (id ? document.getElementById(rowId(id)) : null) ?? heading.current;
  }

  useLayoutEffect(() => {
    if (focusAfterWrite) operationFocus()?.focus();
  }, [focusAfterWrite]);

  function select(id: string, edit?: EditTarget) {
    view.current = { ...view.current, node: id };
    savePosition(key, view.current);
    setEditIntent(edit ? { id, target: edit } : undefined);
    setParams(
      (previous) => {
        const next = writeOutlineSelection(previous, {
          kind: "node",
          nodeId: id,
        });
        if (edit) for (const name of ["help", "tool", "run"]) next.delete(name);
        return next;
      },
      { preventScrollReset: true },
    );
  }

  function toggle(id: string) {
    const next = new Set(closed);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    view.current = { ...view.current, collapsed: [...next] };
    savePosition(key, view.current);
    setClosed(next);
  }

  function show(id?: string, focus = true) {
    if (focus) nextFocus.current = id ?? null;
    setTrash(false);
    if (id) {
      const live = cache.getQueryData<typeof tree.data>(
        outlineKeys.tree(project.id),
      );
      const fresh = indexOutline(live);
      const visible = new Set(view.current.collapsed);
      let parent = fresh.get(id)?.node.parent_id;
      while (parent) {
        visible.delete(parent);
        parent = fresh.get(parent)?.node.parent_id;
      }
      view.current.collapsed = [...visible];
      setClosed(visible);
      if (focus || view.current.node !== id) select(id);
    } else {
      delete view.current.node;
      savePosition(key, view.current);
      setParams(
        (previous) => writeOutlineSelection(previous, { kind: "outline" }),
        { replace: true, preventScrollReset: true },
      );
    }
  }

  async function refresh() {
    await Promise.all([
      cache.invalidateQueries({
        queryKey: outlineKeys.tree(project.id),
        exact: true,
      }),
      cache.invalidateQueries({
        queryKey: outlineKeys.contents(project.id),
        exact: true,
      }),
      cache.invalidateQueries({ queryKey: outlineKeys.trash(project.id) }),
    ]);
  }

  function begin(next: Operation) {
    keyboardUndo.current = undefined;
    setMessage(undefined);
    setAction(next);
  }

  async function prepare(
    node: TreeNode,
    includeChildren = false,
    moving = false,
  ): Promise<number> {
    if (!store)
      throw new ApiError(
        0,
        "draft_unavailable",
        t("outline:saveBeforeStructure"),
      );
    const structureError = () =>
      new ApiError(0, "draft_unavailable", t("outline:saveBeforeStructure"));
    const ownDraft = (scope: ReturnType<typeof nodeScope>) =>
      store
        .list(account.id, scope)
        .find((draft) => draft.tabId === store.tabId);
    if (includeChildren) {
      const draftedIds = new Set(
        store
          .list(account.id)
          .filter(
            ({ scope, tabId }) =>
              scope.projectId === project.id && tabId === store.tabId,
          )
          .map(({ scope }) => scope.resourceId),
      );
      const children = [...node.children];
      for (const child of children) {
        children.push(...child.children);
        if (draftedIds.has(child.id)) await prepare(child);
      }
    }
    const scope = nodeScope(account.id, project.id, node.id);
    const change = store.pendingRevisionChange(scope);
    if (change) await change;
    await store.waitForSave(scope);
    const draft = ownDraft(scope);
    let revision = Math.max(
      node.revision,
      savedRevisions.current.get(node.id) ?? 0,
    );
    if (!draft) return revision;
    if (moving && draft.retryRequired && draft.revision === revision)
      return revision;
    if (draft.retryRequired || draft.failed) throw structureError();
    await store.save(draft, async () => {
      const confirmed = await patchNode(api, draft);
      revision = confirmed.revision;
      cacheVersionedRecord(
        cache,
        outlineKeys.node(project.id, node.id),
        confirmed,
      );
      return confirmed.revision;
    });
    if (ownDraft(scope)) throw structureError();
    return revision;
  }

  async function moveWithDraft(
    node: TreeNode,
    placement: Placement,
    unplace = false,
  ) {
    if (!store)
      throw new ApiError(
        0,
        "draft_unavailable",
        t("outline:saveBeforeStructure"),
      );
    const revision = await prepare(node, false, true);
    return store.changeRevision(
      nodeScope(account.id, project.id, node.id),
      revision,
      async () => {
        const result = await moveNode(
          api,
          project.id,
          node.id,
          revision,
          placement,
          unplace,
        );
        savedRevisions.current.set(node.id, result.revision);
        cacheVersionedRecord(
          cache,
          outlineKeys.node(project.id, node.id),
          result,
        );
        return result;
      },
    );
  }

  function complete(id: string | undefined) {
    if (!action) return;
    if (action.kind === "delete") {
      const entry = index.get(action.node.id);
      setRemoved(action.node);
      setUndoError(undefined);
      const next =
        entry?.siblings[entry.index + 1]?.id ??
        (entry ? entry.siblings[entry.index - 1]?.id : undefined) ??
        action.node.parent_id ??
        indexOutline(
          cache.getQueryData<typeof tree.data>(outlineKeys.tree(project.id)),
        )
          .keys()
          .next().value;
      show(next);
    } else if (id) {
      void cache.invalidateQueries({
        queryKey: outlineKeys.node(project.id, id),
      });
      if (action.kind === "restore") {
        setRemoved((previous) => (previous?.id === id ? undefined : previous));
        setMessage(t("outline:restored"));
      }
      show(id);
    }
    setAction(undefined);
  }

  async function undoRemoval() {
    if (!removed || undoing) return;
    setUndoing(true);
    setUndoError(undefined);
    try {
      const { data } = await api.POST(
        "/api/projects/{project_id}/outline/nodes/{node_id}/restore",
        {
          params: { path: pathFor(project.id, removed.id) },
        },
      );
      if (data?.id !== removed.id)
        throw new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      cacheVersionedRecord(cache, outlineKeys.node(project.id, data.id), data);
      await refresh();
      void cache.invalidateQueries({
        queryKey: outlineKeys.node(project.id, data.id),
      });
      setRemoved(undefined);
      setMessage(t("outline:restored"));
      show(data.id);
      requestFocus((count) => count + 1);
    } catch (failure) {
      if (
        failure instanceof ApiError &&
        ![
          "auth.authentication_required",
          "auth.password_change_required",
          "auth.origin_not_allowed",
        ].includes(failure.code)
      ) {
        setUndoError(failure.message);
        if (["network", "unexpected", "not_found"].includes(failure.code))
          await refresh();
      }
    } finally {
      setUndoing(false);
    }
  }

  function shortcut(id: string, kind: MoveDirection | "after" | "under") {
    const entry = index.get(id);
    if (!entry) return;
    if (kind === "after" || kind === "under") {
      if (!entry.placed) {
        setMessage(t("outline:placeBeforeAdding"));
        return;
      }
      if (kind === "under" && entry.level >= depthLimit) {
        setMessage(t("outline:depthLimit"));
        return;
      }
      begin({ kind: "create", placement: near(entry, kind) });
    } else {
      keyboardQueue.current.push({ id, direction: kind });
      void drainKeyboardQueue();
    }
  }

  async function drainKeyboardQueue() {
    if (keyboardBusy.current) return;
    keyboardBusy.current = true;
    try {
      while (mounted.current && keyboardQueue.current.length > 0) {
        const next = keyboardQueue.current.shift()!;
        const fresh = indexOutline(
          cache.getQueryData<typeof tree.data>(outlineKeys.tree(project.id)),
        );
        const entry = fresh.get(next.id);
        if (entry && !(await moveByKeyboard(entry, next.direction, fresh))) {
          keyboardQueue.current = [];
          break;
        }
      }
    } finally {
      keyboardBusy.current = false;
    }
  }

  async function moveByKeyboard(
    entry: Entry,
    direction: MoveDirection,
    fresh: Map<string, Entry>,
  ) {
    const { node } = entry;
    const previous = keyboardUndo.current;
    const undo =
      previous?.id === node.id && previous.direction === direction
        ? previous
        : undefined;
    const move = undo ? undefined : keyboardMove(entry, direction, fresh);
    const destination = move && fresh.get(move.target);
    const placement =
      undo?.placement ??
      (destination && move ? near(destination, move.relation) : undefined);
    if (!placement) {
      setMessage(t("outline:moveUnavailable"));
      return true;
    }
    if (!store) {
      setMessage(t("outline:saveBeforeStructure"));
      return false;
    }
    setMessage(undefined);
    try {
      const moved = await moveWithDraft(
        {
          ...node,
          revision: undo?.revision ?? node.revision,
        },
        placement,
      );
      keyboardUndo.current = undo
        ? undefined
        : {
            id: node.id,
            direction: opposite[direction],
            placement: originalPlacement(entry),
            revision: moved.revision,
          };
      await refresh();
      void cache.invalidateQueries({
        queryKey: outlineKeys.node(project.id, node.id),
      });
      if (!mounted.current) return false;
      setMessage(undo ? t("outline:moveUndone") : t("outline:keyboardMoved"));
      const focus = document.activeElement;
      const returnToRow =
        focus === document.body || focus?.id === rowId(node.id);
      if (returnToRow || view.current.node === node.id)
        show(node.id, returnToRow);
      if (returnToRow) requestFocus((count) => count + 1);
      return true;
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError")
        return false;
      setMessage(structureFailure(error, t).message);
      await refresh();
      return false;
    }
  }

  function finishStretch(end: Entry) {
    const from = start ? index.get(start) : undefined;
    if (!from || !validStretch(from, end)) return;
    setParams(
      (previous) =>
        writeOutlineSelection(previous, {
          kind: "span",
          parentId: from.node.parent_id,
          afterId: from.node.id,
          beforeId: end.node.id,
        }),
      { preventScrollReset: true },
    );
    setStart(undefined);
  }

  async function openHelp(
    flushDraft: () => Promise<DraftSaveResult<NodeDetail>>,
  ) {
    if (openingHelp.current) return;
    openingHelp.current = true;
    setHelpError(undefined);
    try {
      if ((await flushDraft()).status !== "confirmed") {
        if (mounted.current) setHelpError(t("assist:saveBeforeHelp"));
        return;
      }
      await refresh();
      if (!mounted.current) return;
      setParams(
        (previous) => {
          const next =
            selected && readOutlineSelection(previous).kind === "outline"
              ? writeOutlineSelection(previous, {
                  kind: "node",
                  nodeId: selected,
                })
              : new URLSearchParams(previous);
          next.set("help", "tools");
          return next;
        },
        { preventScrollReset: true },
      );
    } catch (error) {
      if (mounted.current)
        setHelpError(
          error instanceof ApiError ? error.message : t("errors:unexpected"),
        );
    } finally {
      openingHelp.current = false;
    }
  }

  function nodeActions(entry: Entry) {
    const { node } = entry;
    return (
      <div className={styles.nodeActions} data-outline-editor-action>
        <ActionMenu
          label={t("outline:nodeActions")}
          align="end"
          actions={[
            ...(entry.placed
              ? [
                  {
                    id: "before",
                    group: "create",
                    label: t("outline:addBefore"),
                    onSelect: () =>
                      begin({
                        kind: "create",
                        placement: near(entry, "before"),
                      }),
                  },
                  {
                    id: "after",
                    group: "create",
                    label: t("outline:addAfter"),
                    onSelect: () =>
                      begin({
                        kind: "create",
                        placement: near(entry, "after"),
                      }),
                  },
                  entry.level < depthLimit
                    ? {
                        id: "under",
                        group: "create",
                        label: t("outline:addUnder"),
                        onSelect: () =>
                          begin({
                            kind: "create",
                            placement: near(entry, "under"),
                          }),
                      }
                    : {
                        id: "under",
                        group: "create",
                        label: t("outline:addUnder"),
                        disabledReason: t("outline:depthLimit"),
                      },
                  {
                    id: "start",
                    group: "range",
                    label: t("outline:stretchStart"),
                    onSelect: () => setStart(node.id),
                  },
                  {
                    id: "end",
                    group: "range",
                    label: t("outline:stretchEnd"),
                    ...(validStretch(
                      start ? index.get(start) : undefined,
                      entry,
                    )
                      ? { onSelect: () => finishStretch(entry) }
                      : { disabledReason: t("outline:stretchRule") }),
                  },
                ]
              : []),
            {
              id: "move",
              group: "move",
              label: entry.placed ? t("outline:move") : t("outline:place"),
              onSelect: () => begin({ kind: "move", source: entry }),
            },
            ...(entry.placed
              ? [
                  {
                    id: "take",
                    group: "move",
                    label: t("outline:takeOut"),
                    ...(node.children.length
                      ? { disabledReason: t("outline:takeOutRule") }
                      : {
                          onSelect: () =>
                            begin({ kind: "unplace", source: entry }),
                        }),
                  },
                ]
              : []),
            {
              id: "delete",
              group: "delete",
              destructive: true,
              label: t("outline:delete"),
              onSelect: () => begin({ kind: "delete", node }),
            },
          ]}
        />
      </div>
    );
  }

  const side = (
    <div
      className={styles.treePane}
      ref={sidebar}
      onScroll={(event) => {
        view.current.scroll = event.currentTarget.scrollTop;
        savePosition(key, view.current);
      }}
    >
      <div className={styles.heading}>
        <h2 tabIndex={-1} ref={heading}>
          {t("outline:navigation")}
        </h2>
        <button
          className={styles.quiet}
          type="button"
          aria-expanded={showFilters}
          onClick={() => setShowFilters(!showFilters)}
        >
          {filtered ? t("outline:activeFilter") : t("outline:filter")}
        </button>
      </div>
      {showFilters && (
        <div className={styles.filters}>
          <label>
            {t("outline:filterText")}
            <input
              type="search"
              value={filterInput}
              onCompositionStart={() => {
                filterComposing.current = true;
              }}
              onCompositionEnd={(event) => {
                filterComposing.current = false;
                const text = event.currentTarget.value;
                setFilterInput(text);
                setFilter((previous) => ({ ...previous, text }));
              }}
              onChange={(event) => {
                const text = event.currentTarget.value;
                setFilterInput(text);
                if (!filterComposing.current)
                  setFilter((previous) => ({ ...previous, text }));
              }}
            />
          </label>
          <label>
            {t("outline:state")}
            <select
              value={filter.state}
              onChange={(event) =>
                setFilter({
                  ...filter,
                  state: event.currentTarget.value as Filters["state"],
                })
              }
            >
              <option value="">{t("outline:allStates")}</option>
              {states.map((state) => (
                <option key={state} value={state}>
                  {t(`common:codes.State.${state}`)}
                </option>
              ))}
            </select>
          </label>
          <label>
            <input
              type="checkbox"
              checked={filter.pinned}
              onChange={(event) =>
                setFilter({ ...filter, pinned: event.currentTarget.checked })
              }
            />
            {t("outline:pinnedOnly")}
          </label>
          {contents.isFetching && <p role="status">{t("common:loading")}</p>}
          {contents.error && filter.text.trim() && (
            <ErrorState
              heading="h3"
              message={contents.error.message}
              retry={() => void contents.refetch()}
            />
          )}
        </div>
      )}
      {filtered && !placed.length && !unplaced.length && (
        <p>{t("outline:noMatches")}</p>
      )}
      {start && !trash && (
        <p className={styles.stretchHint} role="status">
          {t("outline:stretchRule")}
        </p>
      )}
      {placed.length ? (
        <OutlineTree
          nodes={placed}
          label={t("outline:tree")}
          selected={selected}
          closed={filtered ? filterClosed : closed}
          toggle={
            filtered
              ? (id) =>
                  setFilterClosed((previous) => {
                    const next = new Set(previous);
                    if (!next.delete(id)) next.add(id);
                    return next;
                  })
              : toggle
          }
          select={select}
          language={project.writing_language}
          shortcut={shortcut}
          range={interval}
          failed={draftIssues.map(({ scope }) => scope.resourceId)}
        />
      ) : null}
      {tree.data && (
        <section className={styles.unplaced}>
          <div className={styles.heading}>
            <h3>{t("outline:unplaced")}</h3>
            <button
              className={styles.quiet}
              type="button"
              onClick={() => begin({ kind: "create", unplaced: true })}
            >
              {t("outline:addUnplaced")}
            </button>
          </div>
          {unplaced.length > 0 && (
            <OutlineTree
              unplaced
              nodes={unplaced}
              label={t("outline:unplaced")}
              selected={selected}
              closed={closed}
              toggle={toggle}
              select={select}
              language={project.writing_language}
              shortcut={shortcut}
              failed={draftIssues.map(({ scope }) => scope.resourceId)}
            />
          )}
        </section>
      )}
      {tree.data && !trash && (
        <div className={styles.controls}>
          {first && (
            <button
              className={styles.quiet}
              type="button"
              onClick={() => begin({ kind: "create" })}
            >
              {t("outline:addRoot")}
            </button>
          )}
          <button
            className={styles.quiet}
            type="button"
            onClick={() => setTrash(true)}
          >
            {t("outline:recentlyDeleted")}
          </button>
          {(start || anchor.kind === "span") && (
            <button
              className={styles.quiet}
              type="button"
              onClick={() => {
                setStart(undefined);
                setParams(
                  (previous) =>
                    writeOutlineSelection(
                      previous,
                      selected
                        ? { kind: "node", nodeId: selected }
                        : { kind: "outline" },
                    ),
                  { preventScrollReset: true },
                );
              }}
            >
              {t("outline:clearStretch")}
            </button>
          )}
        </div>
      )}
    </div>
  );

  function nodeRegion() {
    if (tree.isPending)
      return (
        <div role="status" aria-label={t("common:loading")}>
          {t("common:loading")}
        </div>
      );
    if (tree.error && !tree.data)
      return (
        <ErrorState
          message={tree.error.message}
          retry={() => void tree.refetch()}
        />
      );
    if (emptyOutline)
      return (
        <EmptyState
          title={project.name}
          description={`${t("outline:emptyHelp")} ${t("assist:importOutlineHelp")}`}
          illustrated
          standalone
          actions={
            <>
              <FirstNodeAction onClick={() => begin({ kind: "create" })}>
                {t("outline:addFirst")}
              </FirstNodeAction>
              <ImportAction
                onClick={() =>
                  setParams({ help: "start", tool: "import_outline" })
                }
              >
                {t("common:codes.ToolCode.import_outline")}
              </ImportAction>
            </>
          }
        />
      );
    if (!selected || !store) return <LoadingState />;
    const scope = nodeScope(account.id, project.id, selected);
    if (
      node.error instanceof ApiError &&
      (node.error.status === 404 || node.error.status === 422)
    ) {
      const drafts = store.list(account.id, scope);
      const candidate =
        drafts.find((entry) => entry.tabId === store.tabId) ?? drafts[0];
      if (candidate) {
        const fields = candidate.fields as Partial<Editable>;
        const deleted: NodeDetail = node.data ?? {
          id: selected,
          title: candidate.title,
          state: "rough",
          pinned: false,
          body: null,
          purpose: null,
          parent_id: null,
          origin_item_id: null,
          position: null,
          revision: candidate.revision,
          created_at: "",
          updated_at: "",
          ...fields,
        };
        return (
          <NodeEditor
            key={selected}
            node={deleted}
            deleted
            scope={scope}
            store={store}
            language={project.writing_language}
            select={select}
          />
        );
      }
      return (
        <ErrorState message={t("outline:notFound")}>
          {first && first !== selected && (
            <button type="button" onClick={() => select(first)}>
              {t("outline:selectFirst")}
            </button>
          )}
          {!first && (
            <button type="button" onClick={() => begin({ kind: "create" })}>
              {t("outline:addFirst")}
            </button>
          )}
        </ErrorState>
      );
    }
    if (node.error && !node.data)
      return (
        <ErrorState
          message={node.error.message}
          retry={() => void node.refetch()}
        />
      );
    if (!node.data) return <LoadingState />;
    const trail =
      ancestors(tree.data?.tree ?? [], selected) ??
      ancestors(tree.data?.unplaced ?? [], selected) ??
      [];
    return (
      <>
        <NodeEditor
          key={selected}
          node={node.data}
          scope={scope}
          store={store}
          language={project.writing_language}
          path={trail.map((parent) => (
            <span key={parent.id}>
              <span lang={project.writing_language}>{parent.title}</span>{" "}
              <span aria-hidden="true">›</span>
            </span>
          ))}
          select={select}
          editIntent={editIntent?.id === selected ? editIntent : undefined}
          actions={(flushDraft) => (
            <>
              <QuietAction
                ref={helpButton}
                data-outline-editor-action
                onClick={() => void openHelp(flushDraft)}
              >
                {t("assist:help")}
              </QuietAction>
              {index.get(selected) && nodeActions(index.get(selected)!)}
            </>
          )}
        />
        <WrittenAs
          key={"written-as:" + selected}
          nodeId={selected}
          sceneIds={node.data.scene_ids ?? []}
          beforeCreate={async () => {
            const row = index.get(selected);
            if (row) await prepare(row.node);
          }}
          onCreated={() => {
            void cache.invalidateQueries({
              queryKey: outlineKeys.all(project.id),
            });
          }}
        />
      </>
    );
  }

  const emptyOutline = Boolean(tree.data && !first && !selected);
  const importReady = useToolCatalogue(emptyOutline).data?.some(
    (tool) => tool.tool === "import_outline" && tool.ready,
  );
  const FirstNodeAction = importReady ? QuietAction : PrimaryAction;
  const ImportAction = importReady ? PrimaryAction : QuietAction;
  const receipt = (
    <>
      {message && <p role="status">{message}</p>}
      {removed && (
        <Notice
          tone="success"
          action={
            <button
              className={styles.quiet}
              type="button"
              aria-disabled={undoing || undefined}
              onClick={() => void undoRemoval()}
            >
              {t("outline:putBack")}
            </button>
          }
        >
          {t("outline:deletedNotice", {
            title: removed.title,
            count: descendants(removed),
          })}
        </Notice>
      )}
      {undoError && <Notice tone="warning">{undoError}</Notice>}
    </>
  );
  return (
    <ProjectPage
      layout={helpOpen ? "outline-help" : "outline"}
      sidebar={
        <div
          className={styles.outlineSidebar}
          data-help={helpOpen || undefined}
          data-expanded={helpTreeOpen || undefined}
        >
          {helpOpen && (
            <QuietAction
              className={styles.helpTreeToggle}
              aria-controls="outline-help-tree"
              aria-expanded={helpTreeOpen}
              onClick={() => setHelpTreeOpen((open) => !open)}
            >
              {helpTreeOpen
                ? t("outline:closeHelpTree")
                : t("outline:openHelpTree")}
            </QuietAction>
          )}
          <div id="outline-help-tree" className={styles.sidebarTree}>
            {side}
          </div>
        </div>
      }
      state={tree.isFetching && tree.data ? "refreshing" : "ready"}
    >
      <div className={styles.work}>
        <ImportedProjectNotice key={project.id} projectId={project.id} />
        {!trash && receipt}
        {helpError && <Notice tone="warning">{helpError}</Notice>}
        {trash ? (
          <OutlineTrash
            project={project.id}
            language={project.writing_language}
            index={index}
            receipt={receipt}
            back={() => {
              setTrash(false);
              requestAnimationFrame(() => heading.current?.focus());
            }}
            restore={(node) => begin({ kind: "restore", node })}
          />
        ) : helpOpen && tree.data ? (
          <HelpWorkspace
            key={project.id}
            outline={tree.data}
            projectId={project.id}
            language={project.writing_language}
          />
        ) : emptyOutline ? (
          nodeRegion()
        ) : (
          <div className={styles.detailsFrame}>
            <FoldingDetails
              layout="outline"
              showCover={cover}
              details={
                <>
                  <div className={styles.coverHeading}>
                    <strong lang={project.writing_language}>
                      {project.name}
                    </strong>
                    <CoverSwitch visible={cover} onChange={setCover} />
                  </div>
                  <InvolvedCards
                    node={node.data}
                    language={project.writing_language}
                  />
                </>
              }
            >
              {draftIssues.some(
                ({ scope }) => scope.resourceId !== selected,
              ) && (
                <Notice tone="warning">
                  {draftIssues
                    .filter(({ scope }) => scope.resourceId !== selected)
                    .map(({ scope, title, version }) => (
                      <p key={version}>
                        <QuietAction onClick={() => select(scope.resourceId)}>
                          {t("outline:failedNode", { title })}
                        </QuietAction>
                      </p>
                    ))}
                </Notice>
              )}
              {nodeRegion()}
            </FoldingDetails>
          </div>
        )}
        {action?.kind === "create" && (
          <CreateNodeDialog
            project={project.id}
            placement={action.placement}
            unplaced={action.unplaced}
            refresh={refresh}
            complete={complete}
            restoreFocus={operationFocus}
            close={() => setAction(undefined)}
          />
        )}
        {action && action.kind !== "create" && (
          <StructureDialog
            action={action}
            index={index}
            project={project.id}
            language={project.writing_language}
            refresh={refresh}
            complete={complete}
            restoreFocus={operationFocus}
            prepare={prepare}
            move={moveWithDraft}
            close={() => setAction(undefined)}
          />
        )}
      </div>
    </ProjectPage>
  );
}
