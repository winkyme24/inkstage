import type { components } from "../../api/schema";

export type OutlineSelection =
  | { kind: "outline" }
  | { kind: "node"; nodeId: string }
  | {
      kind: "span";
      parentId: string | null;
      afterId: string | null;
      beforeId: string | null;
    };

export function readOutlineSelection(
  params: URLSearchParams,
): OutlineSelection {
  const afterId = params.get("after");
  const beforeId = params.get("before");
  if (afterId || beforeId) {
    return { kind: "span", parentId: params.get("parent"), afterId, beforeId };
  }
  const nodeId = params.get("node");
  return nodeId ? { kind: "node", nodeId } : { kind: "outline" };
}

/** Preserve the editor's current node for a stretch, and preserve unrelated query parameters. */
export function writeOutlineSelection(
  params: URLSearchParams,
  selection: OutlineSelection,
) {
  const next = new URLSearchParams(params);
  for (const key of ["parent", "after", "before"]) next.delete(key);
  if (selection.kind === "node") next.set("node", selection.nodeId);
  else if (selection.kind === "outline") next.delete("node");
  else {
    if (selection.parentId) next.set("parent", selection.parentId);
    if (selection.afterId) next.set("after", selection.afterId);
    if (selection.beforeId) next.set("before", selection.beforeId);
  }
  return next;
}

export function selectionAnchor(
  selection: OutlineSelection,
): components["schemas"]["Anchor"] {
  switch (selection.kind) {
    case "outline":
      return {};
    case "node":
      return { node_id: selection.nodeId };
    case "span":
      return {
        parent_id: selection.parentId,
        after_id: selection.afterId,
        before_id: selection.beforeId,
      };
  }
}
