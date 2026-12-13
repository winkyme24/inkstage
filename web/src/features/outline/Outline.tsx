import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { FoldingDetails } from "../../shared/VisualPieces";
import { getDraftStore } from "../../shared/draft-store";
import type { DraftStore } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { HelpWorkspace } from "../assist/HelpWorkspace";
import { NodeEditor } from "./NodeEditor";
import { OutlineTree } from "./OutlineTree";
import type { EditTarget } from "./OutlineTree";
import { outlineKeys } from "./keys";
import { addNode, cleanText, loadNode, nodeScope } from "./outline-data";
import type { Editable, NodeDetail } from "./outline-data";
import { writeOutlineSelection } from "./selection";
import styles from "./Outline.module.css";

type Position = { collapsed: string[]; node?: string; scroll: number };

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
    <section>
      <h2>{t("outline:involved")}</h2>
      {node?.entities?.length ? (
        <ul className={styles.cards}>
          {node.entities.map((entity) => (
            <li key={entity.id}>
              {"missing" in entity ? (
                <p>{t("outline:missingCard")}</p>
              ) : (
                <>
                  <span className={styles.cardMark} aria-hidden="true">
                    {Array.from(entity.name)[0]}
                  </span>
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
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/outline/nodes", {
          params: { path: { project_id: project.id } },
          signal,
        })
      ).data,
  });
  const first = tree.data?.tree[0]?.id ?? tree.data?.unplaced[0]?.id;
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
      <h2>{t("outline:navigation")}</h2>
      {tree.data?.tree.length ? (
        <OutlineTree
          nodes={tree.data.tree}
          label={t("outline:tree")}
          selected={selected}
          closed={closed}
          toggle={toggle}
          select={select}
          language={project.writing_language}
        />
      ) : null}
      {tree.data?.unplaced.length ? (
        <section className={styles.unplaced}>
          <h3>{t("outline:unplaced")}</h3>
          <OutlineTree
            nodes={tree.data.unplaced}
            label={t("outline:unplaced")}
            selected={selected}
            closed={closed}
            toggle={toggle}
            select={select}
            language={project.writing_language}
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
            <button type="button" onClick={() => setAdding(true)}>
              {t("outline:addFirst")}
            </button>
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
    return (
      <NodeEditor
        key={selected}
        node={node.data}
        scope={scope}
        store={store}
        language={project.writing_language}
        select={select}
        editIntent={editIntent?.id === selected ? editIntent : undefined}
      />
    );
  }

  return (
    <ProjectPage
      title={t("outline:navigation")}
      sidebar={side}
      workspace={helpOpen}
      actions={
        !helpOpen && first ? (
          <button
            type="button"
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
          </button>
        ) : undefined
      }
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
          showCover={cover}
          details={
            <>
              <div className={styles.coverHeading}>
                <strong lang={project.writing_language}>{project.name}</strong>
                <button
                  type="button"
                  onClick={() => setCover((previous) => !previous)}
                >
                  {cover ? t("outline:hideCover") : t("outline:showCover")}
                </button>
              </div>
              <InvolvedCards
                node={node.data}
                language={project.writing_language}
              />
            </>
          }
        >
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
