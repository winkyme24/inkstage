import { keepNewestRevision } from "../../shared/record-cache";
import { useQueries, useQuery } from "@tanstack/react-query";
import { useId, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useSearchParams } from "react-router";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { Pagination } from "../../shared/Collection";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { outlineKeys } from "../outline/keys";
import { loadNode } from "../outline/outline-data";
import type { OutlineData, TreeNode } from "../outline/outline-data";
import {
  readOutlineSelection,
  writeOutlineSelection,
} from "../outline/selection";
import type { OutlineSelection } from "../outline/selection";
import { runKeys } from "./keys";
import {
  type Run,
  runPath,
  type RunEntry,
  type Tool,
  useToolCatalogue,
} from "./queries";
import {
  anchorTitles,
  outlineIndex,
  selectionContext,
  selectionFromRun,
} from "./selectionContext";
import { StartTool } from "./StartTool";
import { Adoptions } from "./Adoptions";
import { EraseRunDialog, RunPane, RunCost, RunStatus } from "./RunPane";
import styles from "./Help.module.css";

const toolOrder: Tool["tool"][] = [
  "bridge",
  "enrich_cast",
  "stress_test",
  "free_question",
  "justify",
  "flesh_out",
  "ground_emotion",
  "arrange",
];

export function toolUnavailable(
  tool: Tool,
  selection: OutlineSelection,
  outline: OutlineData,
  nodeDetail?: { purpose?: string | null },
) {
  if (!tool.anchors.includes(selection.kind)) return "anchor";
  const index = outlineIndex(outline);
  if (selection.kind === "span") {
    const { parentId, afterId, beforeId } = selection;
    const after = afterId ? index.get(afterId) : undefined;
    const before = beforeId ? index.get(beforeId) : undefined;
    if (
      (parentId && index.get(parentId)?.position == null) ||
      (afterId &&
        (!after || after.position == null || after.parent_id !== parentId)) ||
      (beforeId &&
        (!before ||
          before.position == null ||
          before.parent_id !== parentId)) ||
      (after?.position != null &&
        before?.position != null &&
        after.position >= before.position) ||
      (tool.tool === "bridge" && !afterId && !beforeId)
    )
      return "stretch";
  }
  if (selection.kind === "node" && !index.has(selection.nodeId))
    return "missing";
  if (selection.kind === "node" && tool.tool === "ground_emotion") {
    if (!nodeDetail) return "checking";
    if (!nodeDetail.purpose?.trim()) return "purpose";
  }
  if (tool.tool === "arrange" && !outline.unplaced.length) return "unplaced";
  if (
    selection.kind === "node" &&
    tool.tool !== "free_question" &&
    outline.unplaced.some(({ id }) => selection.nodeId === id)
  )
    return "placed";
  if (!tool.ready) return "key";
}

export function useToolReason() {
  const { t } = useTranslation();
  return (
    tool: Tool,
    selection: OutlineSelection,
    outline: OutlineData,
    nodeDetail?: { purpose?: string | null },
  ) => {
    switch (toolUnavailable(tool, selection, outline, nodeDetail)) {
      case "stretch":
        return tool.tool === "bridge"
          ? t("assist:invalidStretch") + " " + t("assist:chooseBridgeStretch")
          : t("assist:invalidStretch");
      case "missing":
        return t("assist:anchorMissing");
      case "checking":
        return t("assist:checkingPurpose");
      case "purpose":
        return t("assist:needsPurpose");
      case "key":
        return t("assist:keyNeeded");
      case "unplaced":
        return t("assist:needsUnplaced");
      case "placed":
        return t("assist:needsPlaced");
      case "anchor":
        if (tool.tool === "bridge") return t("assist:chooseBridgeStretch");
        if (tool.anchors.includes("span") && tool.anchors.includes("outline"))
          return t("assist:needsSpanOrOutline");
        if (tool.anchors.includes("span")) return t("assist:needsSpan");
        if (tool.anchors.includes("node")) return t("assist:needsNode");
        return t("assist:needsOutline");
    }
  };
}

function ToolMenu({
  tools,
  selection,
  outline,
  nodeDetail,
  open,
  close,
}: {
  tools: Tool[];
  selection: OutlineSelection;
  outline: OutlineData;
  nodeDetail?: { purpose?: string | null };
  open: (tool: Tool) => void;
  close: () => void;
}) {
  const { t } = useTranslation();
  const reasonFor = useToolReason();
  const descriptionId = useId();
  const summaries: Partial<Record<Tool["tool"], string>> = {
    bridge: t("assist:bridgeHelp"),
    enrich_cast: t("assist:enrichHelp"),
    stress_test: t("assist:stressHelp"),
    free_question: t("assist:questionHelp"),
    justify: t("assist:justifyHelp"),
    flesh_out: t("assist:fleshHelp"),
    ground_emotion: t("assist:emotionHelp"),
    arrange: t("assist:arrangeHelp"),
  };
  const rows = tools
    .slice()
    .sort(
      (left, right) =>
        Number(Boolean(reasonFor(left, selection, outline, nodeDetail))) -
          Number(Boolean(reasonFor(right, selection, outline, nodeDetail))) ||
        toolOrder.indexOf(left.tool) - toolOrder.indexOf(right.tool),
    );
  return (
    <div
      className={styles.toolList}
      role="group"
      aria-label={t("assist:tools")}
    >
      {rows.map((tool) => {
        const reason = reasonFor(tool, selection, outline, nodeDetail);
        return (
          <button
            key={tool.tool}
            type="button"
            aria-disabled={Boolean(reason)}
            aria-describedby={descriptionId + tool.tool}
            aria-labelledby={descriptionId + tool.tool + "-name"}
            onClick={() => {
              if (!reason) open(tool);
            }}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing || event.keyCode === 229) {
                if (event.key === "Enter") event.preventDefault();
                return;
              }
              if (event.key === "Escape") {
                event.preventDefault();
                close();
                return;
              }
              const buttons = [
                ...(event.currentTarget.parentElement?.querySelectorAll(
                  "button",
                ) ?? []),
              ];
              const index = buttons.indexOf(event.currentTarget);
              const target = {
                ArrowDown: (index + 1) % buttons.length,
                ArrowUp: (index - 1 + buttons.length) % buttons.length,
                Home: 0,
                End: buttons.length - 1,
              }[event.key];
              if (target === undefined) return;
              event.preventDefault();
              buttons[target]?.focus();
            }}
          >
            <span id={descriptionId + tool.tool + "-name"}>
              {tool.tool === "import_outline"
                ? t("assist:pasteOutline")
                : t(`common:codes.ToolCode.${tool.tool}`)}
            </span>
            <small id={descriptionId + tool.tool}>
              {reason ?? summaries[tool.tool]}
            </small>
            {!reason && <span aria-hidden="true">›</span>}
          </button>
        );
      })}
      {rows.some(
        (tool) =>
          toolUnavailable(tool, selection, outline, nodeDetail) === "key",
      ) && (
        <p className={styles.keyHelp}>
          {t("assist:keyNeeded")} <Link to="/me/keys">{t("assist:keys")}</Link>
        </p>
      )}
    </div>
  );
}

function AnchorPreview({
  selection,
  outline,
  projectId,
  language,
  starting,
}: WorkspaceProps & { selection: OutlineSelection; starting: boolean }) {
  const { t } = useTranslation();
  const project = useProject();
  const api = useApi();
  const nodes = useMemo(() => {
    const context = selectionContext(selection, outline);
    return starting
      ? [
          ...context.filter(({ state }) => state === "open"),
          ...context.filter(({ state }) => state !== "open"),
        ]
      : context;
  }, [selection, outline, starting]);
  const details = useQueries({
    queries: nodes.map((node) => ({
      queryKey: outlineKeys.node(projectId, node.id),
      structuralSharing: keepNewestRevision,
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        loadNode(api, projectId, node.id, signal),
    })),
  });
  if (selection.kind === "outline")
    return (
      <section className={styles.context} aria-label={t("assist:anchor")}>
        <h2 className={styles.section}>{t("assist:wholeOutline")}</h2>
        <p className={styles.manuscript} lang={language}>
          {project.name}
        </p>
      </section>
    );
  return (
    <section className={styles.context} aria-label={t("assist:anchor")}>
      {nodes.length === 0 && <p>{t("assist:anchorMissing")}</p>}
      {nodes.map((node, index) => {
        const detail = details[index];
        const gap = selection.kind === "span" && node.state === "open";
        return (
          <article key={node.id}>
            <h2 className={styles.section}>
              {starting &&
                selection.kind === "span" &&
                node.state !== "open" &&
                (node.id === selection.afterId
                  ? t("assist:previousNode")
                  : t("assist:nextNode"))}{" "}
              {gap ? (
                t("common:codes.State.open")
              ) : (
                <span lang={language}>{node.title}</span>
              )}
            </h2>
            {gap && (
              <p className={styles.manuscript} lang={language}>
                {node.title}
              </p>
            )}
            {detail?.isPending && <LoadingState />}
            {detail?.error && (
              <ErrorState
                message={detail.error.message}
                retry={() => void detail.refetch()}
              />
            )}
            {detail?.data?.body && (
              <p className={styles.manuscript} lang={language}>
                {detail.data.body}
              </p>
            )}
          </article>
        );
      })}
    </section>
  );
}

const pageSize = 20;

function RunHistory({
  projectId,
  open,
  language,
  index,
}: {
  projectId: string;
  open: (id: string) => void;
  language: string;
  index: ReadonlyMap<string, TreeNode>;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [params, setParams] = useSearchParams();
  const [erasing, setErasing] = useState<string>();
  const value = Number(params.get("page"));
  const page =
    Number.isSafeInteger(value) && value > 0 && value <= 10_000 ? value : 1;
  const offset = (page - 1) * pageSize;
  const history = useQuery({
    queryKey: runKeys.history(projectId, offset),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/assist/runs", {
          params: {
            path: { project_id: projectId },
            query: { offset, limit: pageSize + 1 },
          },
          signal,
        })
      ).data ?? [],
  });
  function changePage(next: number) {
    setParams(
      (current) => {
        const result = new URLSearchParams(current);
        result.set("page", String(next));
        return result;
      },
      { preventScrollReset: true },
    );
  }
  if (history.isPending) return <LoadingState />;
  if (history.error)
    return (
      <ErrorState
        message={history.error.message}
        retry={() => void history.refetch()}
      />
    );
  const entries: RunEntry[] = history.data.slice(0, pageSize);
  const date = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  return (
    <>
      {entries.length === 0 ? (
        <EmptyState
          title={t("assist:noHistory")}
          description={t("assist:noHistoryHelp")}
        />
      ) : (
        <div className={styles.tableScroll}>
          <table className={styles.history}>
            <thead>
              <tr>
                <th scope="col">{t("assist:tools")}</th>
                <th scope="col">{t("assist:time")}</th>
                <th scope="col" className={styles.historyStatus}>
                  {t("assist:status")}
                </th>
                <th scope="col">{t("assist:anchor")}</th>
                <th scope="col">{t("assist:cost")}</th>
                <th scope="col">{t("assist:historyActions")}</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((run) => {
                const anchor = selectionFromRun(run.anchor);
                const scope =
                  anchor.kind === "outline"
                    ? t("assist:wholeOutline")
                    : anchorTitles(anchor, index)
                        .map((title) => title ?? t("assist:anchorMissing"))
                        .join(" → ") || t("assist:anchorMissing");
                return (
                  <tr key={run.id}>
                    <th scope="row">
                      {t(`common:codes.ToolCode.${run.tool}`)}
                    </th>
                    <td>
                      <time dateTime={run.created_at}>
                        {date.format(new Date(run.created_at))}
                      </time>
                    </td>
                    <td>
                      <RunStatus run={run} />
                    </td>
                    <td>
                      <span lang={language}>{run.anchor_title || scope}</span>
                    </td>
                    <td>
                      <RunCost run={run} />
                    </td>
                    <td>
                      <button
                        type="button"
                        className={styles.quiet}
                        onClick={() => open(run.id)}
                      >
                        {t("assist:viewRun")}
                      </button>
                      <button
                        type="button"
                        className={styles.quiet}
                        onClick={() => setErasing(run.id)}
                      >
                        {t("assist:erase")}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {(page > 1 || history.data.length > pageSize) && (
        <Pagination
          page={page}
          onPrevious={page > 1 ? () => changePage(page - 1) : undefined}
          onNext={
            history.data.length > pageSize
              ? () => changePage(page + 1)
              : undefined
          }
        />
      )}
      {erasing && (
        <EraseRunDialog
          projectId={projectId}
          runId={erasing}
          close={() => setErasing(undefined)}
        />
      )}
    </>
  );
}

type WorkspaceProps = {
  outline: OutlineData;
  projectId: string;
  language: string;
};

export function HelpWorkspace({
  outline,
  projectId,
  language,
}: WorkspaceProps) {
  const { t } = useTranslation();
  const api = useApi();
  const [params, setParams] = useSearchParams();
  const selection = useMemo(() => readOutlineSelection(params), [params]);
  const index = useMemo(() => outlineIndex(outline), [outline]);
  const location = useLocation();
  const run = params.get("run");
  const view = params.get("help");
  const repeatKey = "inkstage:help-setup:" + projectId + ":" + location.key;
  let lastStarted: string | null = null;
  try {
    lastStarted = sessionStorage.getItem(repeatKey);
  } catch {
    // Explicit repeat still works without session storage.
  }
  const findingId = params.get("finding");
  const source =
    params.get("repeat") ?? params.get("findingRun") ?? lastStarted;
  const previousRun = useQuery({
    queryKey: runKeys.detail(projectId, source ?? ""),
    enabled: view === "start" && Boolean(source),
    queryFn: async ({ signal }): Promise<Run> => {
      const { data } = await api.GET(
        "/api/projects/{project_id}/assist/runs/{run_id}",
        {
          params: { path: runPath(projectId, source ?? "") },
          signal,
        },
      );
      if (!data) throw new Error("Missing prior help run");
      return data;
    },
  });
  const finding =
    previousRun.data && "items" in previousRun.data
      ? previousRun.data.items.find(
          (item) => item.id === findingId && item.kind === "finding",
        )
      : undefined;
  const findingText =
    typeof finding?.content.problem === "string"
      ? Array.from(finding.content.problem).slice(0, 2000).join("")
      : undefined;
  const selectedId = selection.kind === "node" ? selection.nodeId : undefined;
  const nodeDetail = useQuery({
    queryKey: outlineKeys.node(projectId, selectedId ?? ""),
    structuralSharing: keepNewestRevision,
    enabled: Boolean(
      !run && view !== "history" && selectedId && index.has(selectedId),
    ),
    queryFn: ({ signal }) => loadNode(api, projectId, selectedId ?? "", signal),
  });
  const tools = useToolCatalogue(
    !run && view !== "history" && view !== "adoptions",
  );
  const entries = (tools.data ?? []).filter(({ anchors }) =>
    anchors.some((anchor) => anchor !== "scene"),
  );
  const tool = entries.find((entry) => entry.tool === params.get("tool"));
  const reasonFor = useToolReason();
  const scopeTitle =
    selection.kind === "node"
      ? index.get(selection.nodeId)?.title
      : selection.kind === "span"
        ? anchorTitles(selection, index)
            .map((title) => title ?? t("assist:anchorMissing"))
            .join(" → ") || t("assist:anchorMissing")
        : t("assist:wholeOutline");

  function navigate(
    panel?: string,
    value?: string,
    anchor?: OutlineSelection,
    repeat?: string,
  ) {
    setParams(
      (current) => {
        const next = anchor
          ? writeOutlineSelection(current, anchor)
          : new URLSearchParams(current);
        for (const key of [
          "help",
          "run",
          "tool",
          "page",
          "adoption",
          "repeat",
          "finding",
          "findingRun",
        ])
          next.delete(key);
        if (panel === "run" && value) next.set("run", value);
        else if (panel) {
          next.set("help", panel);
          if (panel === "start" && value) next.set("tool", value);
          if (panel === "start" && repeat) next.set("repeat", repeat);
          if (panel === "adoptions" && value) next.set("adoption", value);
        }
        return next;
      },
      { preventScrollReset: true },
    );
  }
  if (view === "adoptions")
    return (
      <Adoptions
        projectId={projectId}
        selected={params.get("adoption")}
        index={index}
        language={language}
        open={(id) => navigate("adoptions", id)}
        back={() => navigate("tools")}
      />
    );
  if (run)
    return (
      <RunPane
        key={run}
        projectId={projectId}
        runId={run}
        index={index}
        language={language}
        back={() => navigate("history")}
        outline={() => navigate()}
        start={(previous, anchor) =>
          navigate("start", previous.tool, anchor, previous.id)
        }
        adoptions={() => navigate("adoptions")}
        openAdoption={(id) => navigate("adoptions", id)}
        selectNode={(nodeId) =>
          setParams(
            (current) =>
              writeOutlineSelection(current, { kind: "node", nodeId }),
            { preventScrollReset: true },
          )
        }
      />
    );
  const history = view === "history";
  const title = history
    ? t("assist:history")
    : tool
      ? t(`common:codes.ToolCode.${tool.tool}`)
      : t("assist:help");
  return (
    <section className={styles.surface} aria-labelledby="assist-heading">
      <header className={styles.header}>
        <h1 id="assist-heading" tabIndex={-1}>
          {title}
        </h1>
        <nav className={styles.links} aria-label={t("assist:help")}>
          <button
            type="button"
            className={styles.quiet}
            onClick={() => navigate("adoptions")}
          >
            {t("assist:adoptionHistory")}
          </button>
          {!history &&
            !tool &&
            selection.kind === "span" &&
            params.get("node") && (
              <button
                type="button"
                className={styles.quiet}
                onClick={() =>
                  navigate("tools", undefined, {
                    kind: "node",
                    nodeId: params.get("node")!,
                  })
                }
              >
                {t("assist:oneNode")}
              </button>
            )}
          {!history && !tool && selection.kind !== "outline" && (
            <button
              type="button"
              className={styles.quiet}
              onClick={() => navigate("tools", undefined, { kind: "outline" })}
            >
              {t("assist:wholeOutline")}
            </button>
          )}
          {!history && !tool && scopeTitle && (
            <span className={styles.metadata} lang={language}>
              {scopeTitle}
            </span>
          )}
          {!history && !tool && (
            <button
              type="button"
              className={styles.quiet}
              onClick={() => navigate("history")}
            >
              {t("assist:history")}
            </button>
          )}
          {(history || tool) && (
            <button
              type="button"
              className={styles.quiet}
              onClick={() => navigate("tools")}
            >
              {tool ? t("assist:backHelp") : t("assist:tools")}
            </button>
          )}
          {!tool && (
            <button
              type="button"
              className={styles.quiet}
              onClick={() => navigate()}
            >
              {t("assist:backOutline")}
            </button>
          )}
        </nav>
      </header>
      {history ? (
        <RunHistory
          projectId={projectId}
          open={(id) => navigate("run", id)}
          language={language}
          index={index}
        />
      ) : tools.isPending ? (
        <LoadingState />
      ) : tools.error ? (
        <ErrorState
          message={tools.error.message}
          retry={() => void tools.refetch()}
        />
      ) : (
        <div className={styles.columns}>
          <div>
            {selectedId && nodeDetail.error && (
              <ErrorState
                message={nodeDetail.error.message}
                retry={() => void nodeDetail.refetch()}
              />
            )}
            {tool ? (
              <>
                <h2 className={styles.section}>{t("assist:scope")}</h2>
                <p className={styles.manuscript} lang={language}>
                  {scopeTitle ?? t("assist:anchorMissing")}
                </p>
                {findingId && previousRun.error && (
                  <ErrorState
                    message={previousRun.error.message}
                    retry={() => void previousRun.refetch()}
                  />
                )}
                <StartTool
                  key={
                    tool.tool + JSON.stringify(selection) + (findingId ?? "")
                  }
                  draftSource={findingId ?? undefined}
                  reason={
                    findingId && !findingText
                      ? previousRun.isPending
                        ? t("assist:loadingFinding")
                        : t("assist:findingUnavailable")
                      : reasonFor(tool, selection, outline, nodeDetail.data)
                  }
                  tool={tool}
                  previous={
                    findingText && tool.tool === "bridge"
                      ? { note: findingText }
                      : findingText && tool.tool === "justify"
                        ? { need: findingText }
                        : previousRun.data?.tool === tool.tool
                          ? previousRun.data.input
                          : undefined
                  }
                  selection={selection}
                  projectId={projectId}
                  onCancel={() => navigate("tools")}
                  onStart={(started) => {
                    try {
                      sessionStorage.setItem(repeatKey, started.id);
                    } catch {
                      /* The run remains in history. */
                    }
                    navigate("run", started.id);
                  }}
                  onHistory={() => navigate("history")}
                />
              </>
            ) : entries.length ? (
              <ToolMenu
                tools={entries}
                selection={selection}
                outline={outline}
                nodeDetail={nodeDetail.data}
                open={({ tool }) => {
                  navigate("start", tool);
                }}
                close={() => navigate()}
              />
            ) : (
              <EmptyState
                title={t("assist:noTools")}
                description={t("assist:noToolsHelp")}
              />
            )}
          </div>
          <AnchorPreview
            selection={selection}
            outline={outline}
            projectId={projectId}
            language={language}
            starting={Boolean(tool)}
          />
        </div>
      )}
    </section>
  );
}
