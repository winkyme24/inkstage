import type { QueryClient } from "@tanstack/react-query";
import type { components } from "../../api/schema";
import type { TreeNode } from "../outline/outline-data";
import { outlineKeys } from "../outline/keys";
import { adoptionKeys, assistCardKeys, runKeys } from "./keys";
import type { Run } from "./queries";
import { selectionFromRun } from "./selectionContext";

type Schema = components["schemas"];
export type AdoptionEntry = Schema["AdoptionEntry"];
export type AdoptionDetail = Schema["AdoptionDetail"];
export type AdoptionNode = Schema["AdoptionNode"];
export type UndoPreview = Schema["UndoPreview"];
export type UndoReport = Schema["UndoReport"];
export type NodeIndex = ReadonlyMap<string, TreeNode>;

const beatTools: readonly Run["tool"][] = [
  "justify",
  "flesh_out",
  "ground_emotion",
];
const spanTools: readonly Run["tool"][] = [
  "bridge",
  "free_question",
  "import_outline",
  "enrich_cast",
];

export function supportsAdoption(tool: Run["tool"]) {
  return beatTools.includes(tool) || spanTools.includes(tool);
}

export type Landing =
  | { gap: TreeNode }
  | { unplaced: true }
  | { parent?: TreeNode; after?: TreeNode; before?: TreeNode };

export function adoptionLanding(
  run: Run,
  index: NodeIndex,
  fixAnchor: boolean,
): Landing | undefined {
  const selection = selectionFromRun(run.anchor);
  if (!supportsAdoption(run.tool) || run.status !== "succeeded") return;
  if (selection.kind === "outline" && run.tool === "enrich_cast") {
    return { unplaced: true };
  }
  if (selection.kind === "outline" && run.tool !== "import_outline") return;
  if (selection.kind === "node") {
    if (!beatTools.includes(run.tool) && run.tool !== "free_question") return;
    const node = index.get(selection.nodeId);
    if (!node || node.position === null) return;
    if (
      run.tool === "free_question" &&
      !fixAnchor &&
      node.state === "open" &&
      node.children.length === 0
    ) {
      if (node.scene_ids?.length) {
        return {
          parent: node.parent_id ? index.get(node.parent_id) : undefined,
          before: node,
        };
      }
      if (replaceable(node)) return { gap: node };
    }
    return { parent: node, after: node.children.at(-1) };
  }
  if (selection.kind === "span" && !spanTools.includes(run.tool)) return;

  const parentId = selection.kind === "span" ? selection.parentId : null;
  const parent = parentId ? index.get(parentId) : undefined;
  if (parentId && (!parent || parent.position === null)) return;
  const siblings =
    parent?.children ??
    [...index.values()].filter(
      (node) => node.parent_id === null && node.position !== null,
    );
  const afterId = selection.kind === "span" ? selection.afterId : null;
  const beforeId = selection.kind === "span" ? selection.beforeId : null;
  const after = afterId ? siblings.findIndex(({ id }) => id === afterId) : -1;
  const before = beforeId
    ? siblings.findIndex(({ id }) => id === beforeId)
    : -1;
  if ((afterId && after < 0) || (beforeId && before < 0)) return;
  if (afterId && beforeId) {
    if (after >= before) return;
    const candidate = siblings[after + 1];
    if (before === after + 2 && candidate && replaceable(candidate))
      return { gap: candidate };
  }
  // With both endpoints the server places immediately after the left endpoint.
  const insertion = afterId ? after + 1 : beforeId ? before : siblings.length;
  return {
    parent,
    after: siblings[insertion - 1],
    before: siblings[insertion],
  };
}

function replaceable(node: TreeNode) {
  return (
    node.state === "open" &&
    !node.pinned &&
    node.children.length === 0 &&
    !node.scene_ids?.length
  );
}

export function refreshAdoption(cache: QueryClient, projectId: string) {
  return Promise.all([
    cache.invalidateQueries({ queryKey: outlineKeys.all(projectId) }),
    cache.invalidateQueries({ queryKey: assistCardKeys.all(projectId) }),
    cache.invalidateQueries({ queryKey: adoptionKeys.all(projectId) }),
    cache.invalidateQueries({ queryKey: runKeys.all(projectId) }),
  ]);
}
