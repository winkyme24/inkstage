import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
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
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { HelpWorkspace } from "../assist/HelpWorkspace";
import { useRun } from "../assist/queries";
import { selectionFromRun, stretchRows } from "../assist/selectionContext";
import { NodeEditor } from "./NodeEditor";
import { OutlineTree } from "./OutlineTree";
import type { EditTarget } from "./OutlineTree";
import { outlineKeys } from "./keys";
import {
  addNode,
  cleanText,
  loadNode,
  nodeResource,
  nodeScope,
} from "./outline-data";
import type { Editable, NodeDetail, TreeNode } from "./outline-data";
import { readOutlineSelection, writeOutlineSelection } from "./selection";
import styles from "./Outline.module.css";

type Position = { collapsed: string[]; node?: string; scroll: number };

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

function FirstNode({
  project,
  close,
  select,
}: {
  project: string;
  close: () => void;
  select: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [title, setTitle] = useState("");
  const [error, setError] = useState<ApiError>();
  const [missing, setMissing] = useState(false);

  async function create() {
    if (!title.trim()) {
      setMissing(true);
      return false;
    }
    try {
      const node = await addNode(api, project, { title });
      cache.setQueryData(outlineKeys.node(project, node.id), node);
      await cache.invalidateQueries({
        queryKey: outlineKeys.tree(project),
        exact: true,
      });
      select(node.id);
      close();
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === "AbortError")
        return false;
      const failureDetails =
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:unexpected"));
      setError(failureDetails);
      if (
        failureDetails.code === "network" ||
        failureDetails.code === "unexpected"
      )
        await cache.invalidateQueries({
          queryKey: outlineKeys.tree(project),
          exact: true,
        });
      return false;
    }
  }

  const titleError = error && fieldErrors(error, i18n, ["title"]).title;
  return (
    <ConfirmDialog
      open
      title={t("outline:addFirst")}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      confirmLabel={t("outline:add")}
      onConfirm={create}
    >
      <Field
        label={t("outline:title")}
        error={titleError || (missing ? t("outline:titleRequired") : undefined)}
        control={(props) => (
          <input
            {...props}
            value={title}
            onChange={(event) => {
              setTitle(cleanText(event.target.value));
              setError(undefined);
              setMissing(false);
            }}
          />
        )}
      />
      {error && !titleError && <Notice tone="warning">{error.message}</Notice>}
    </ConfirmDialog>
  );
}

export function Outline() {
  const { t } = useTranslation();
  const project = useProject();
  const account = useSignedInUser();
  const api = useApi();
  const [params, setParams] = useSearchParams();
  const helpOpen = params.has("help") || params.has("run");
  const helpView =
    params.get("run") ?? params.get("tool") ?? params.get("help");
  const previousHelpView = useRef(helpView);
  const helpButton = useRef<HTMLButtonElement>(null);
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
  const [adding, setAdding] = useState(false);
  const sidebar = useRef<HTMLDivElement>(null);
  const didRestoreScroll = useRef(false);
  const tree = useQuery({
    queryKey: outlineKeys.tree(project.id),
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(
        "/api/projects/{project_id}/outline/nodes",
        {
          params: { path: { project_id: project.id } },
          signal,
        },
      );
      if (!data || Array.isArray(data))
        throw new ApiError(0, "unexpected", t("errors:unexpected"));
      return data;
    },
  });
  const first = tree.data?.tree[0]?.id ?? tree.data?.unplaced[0]?.id;
  const run = useRun(project.id, params.get("run"), false);
  const range = useMemo(() => {
    if (!tree.data || !helpOpen) return undefined;
    const selection = run.data
      ? selectionFromRun(run.data.anchor)
      : readOutlineSelection(params);
    return stretchRows(selection, tree.data);
  }, [helpOpen, params, run.data, tree.data]);
  const selected = params.get("node") ?? view.current.node ?? first;
  const node = useQuery({
    queryKey: outlineKeys.node(project.id, selected ?? ""),
    enabled: Boolean(selected && tree.data),
    queryFn: ({ signal }) => loadNode(api, project.id, selected!, signal),
  });

  useEffect(() => {
    void getDraftStore().then(setStore);
  }, []);
  useEffect(() => {
    if (previousHelpView.current === helpView) return;
    previousHelpView.current = helpView;
    if (helpOpen)
      document.getElementById("assist-heading")?.focus({ preventScroll: true });
    else helpButton.current?.focus({ preventScroll: true });
  }, [helpOpen, helpView]);
  useEffect(() => {
    if (!store) return;
    function inspect() {
      if (!store) return;
      setDraftIssues(
        store
          .list(account.id)
          .filter(
            (draft) =>
              draft.tabId === store.tabId &&
              draft.scope.projectId === project.id &&
              draft.scope.resource === nodeResource &&
              (draft.failed || draft.retryRequired || !store.isStored(draft)),
          ),
      );
    }
    inspect();
    return store.subscribe(({ draft }) => {
      if (
        draft.scope.accountId === account.id &&
        draft.scope.projectId === project.id &&
        draft.scope.resource === nodeResource
      )
        inspect();
    });
  }, [account.id, project.id, store]);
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

  const side = (
    <div
      className={styles.treePane}
      ref={sidebar}
      onScroll={(event) => {
        view.current.scroll = event.currentTarget.scrollTop;
        savePosition(key, view.current);
      }}
    >
      <h2 className={styles.treeTitle}>{t("outline:navigation")}</h2>
      {tree.data?.tree.length ? (
        <OutlineTree
          nodes={tree.data.tree}
          label={t("outline:tree")}
          selected={selected}
          closed={closed}
          toggle={toggle}
          select={select}
          language={project.writing_language}
          failed={draftIssues.map(({ scope }) => scope.resourceId)}
          helpRange={range}
        />
      ) : null}
      {tree.data?.unplaced.length ? (
        <section className={styles.unplaced}>
          <h3>{t("outline:unplaced")}</h3>
          <OutlineTree
            unplaced
            nodes={tree.data.unplaced}
            label={t("outline:unplaced")}
            selected={selected}
            closed={closed}
            toggle={toggle}
            select={select}
            language={project.writing_language}
            failed={draftIssues.map(({ scope }) => scope.resourceId)}
          />
        </section>
      ) : null}
    </div>
  );

  function nodeRegion() {
    if (tree.error && !tree.data)
      return (
        <ErrorState
          message={tree.error.message}
          retry={() => void tree.refetch()}
        />
      );
    if (!first && !selected)
      return (
        <EmptyState
          title={t("outline:empty")}
          description={t("outline:emptyHelp")}
          actions={
            <>
              <PrimaryAction
                onClick={() =>
                  setParams({ help: "start", tool: "import_outline" })
                }
              >
                {t("assist:pasteOutline")}
              </PrimaryAction>
              <QuietAction onClick={() => setAdding(true)}>
                {t("outline:addFirst")}
              </QuietAction>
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
            <button type="button" onClick={() => setAdding(true)}>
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
        helpAction={
          <QuietAction
            ref={helpButton}
            onClick={() =>
              setParams(
                (previous) => {
                  const next = new URLSearchParams(previous);
                  next.set("help", "tools");
                  return next;
                },
                { preventScrollReset: true },
              )
            }
          >
            {t("assist:help")}
          </QuietAction>
        }
      />
    );
  }

  return (
    <ProjectPage
      layout="outline"
      sidebar={side}
      state={
        tree.isPending ? "loading" : tree.isFetching ? "refreshing" : "ready"
      }
    >
      {helpOpen && tree.data ? (
        <HelpWorkspace
          key={project.id}
          outline={tree.data}
          projectId={project.id}
          language={project.writing_language}
        />
      ) : (
        <FoldingDetails
          layout="outline"
          showCover={cover}
          details={
            <>
              <div className={styles.coverHeading}>
                <strong lang={project.writing_language}>{project.name}</strong>
                <CoverSwitch visible={cover} onChange={setCover} />
              </div>
              {node.data && !node.error && (
                <InvolvedCards
                  node={node.data}
                  language={project.writing_language}
                />
              )}
            </>
          }
        >
          {draftIssues.some(({ scope }) => scope.resourceId !== selected) && (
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
      )}
      {adding && (
        <FirstNode
          project={project.id}
          select={select}
          close={() => setAdding(false)}
        />
      )}
    </ProjectPage>
  );
}
