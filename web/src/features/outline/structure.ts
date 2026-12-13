import type { components } from "../../api/schema";
import { ApiError } from "../../api/errors";
import type { TFunction } from "i18next";
import type { OutlineData, TreeNode } from "./outline-data";

export const depthLimit = 4;
export type Placement = Pick<
  components["schemas"]["OutlineCreate"],
  "parent_id" | "after_id" | "before_id"
>;
export type MoveDirection = "up" | "down" | "in" | "out";
export type Relation = "before" | "after" | "under";
export type Entry = {
  node: TreeNode;
  level: number;
  index: number;
  siblings: TreeNode[];
  height: number;
  placed: boolean;
};

export function indexOutline(data: OutlineData | undefined) {
  const index = new Map<string, Entry>();
  function enter(siblings: TreeNode[], level: number, placed: boolean) {
    let height = 0;
    siblings.forEach((node, position) => {
      const entry = {
        node,
        level,
        index: position,
        siblings,
        height: 1,
        placed,
      };
      index.set(node.id, entry);
      entry.height += enter(node.children, level + 1, placed);
      height = Math.max(height, entry.height);
    });
    return height;
  }
  if (data) {
    enter(data.tree, 1, true);
    enter(data.unplaced, 1, false);
  }
  return index;
}

export function near(entry: Entry, relation: Relation): Placement {
  const { node } = entry;
  if (relation === "under") return { parent_id: node.id };
  return {
    parent_id: node.parent_id,
    [relation === "after" ? "after_id" : "before_id"]: node.id,
  };
}

export function canMove(
  source: Entry,
  target: Entry,
  relation: Relation,
  index: Map<string, Entry>,
) {
  if (
    !target.placed ||
    target.level + Number(relation === "under") + source.height - 1 > depthLimit
  )
    return false;
  let cursor: Entry | undefined = target;
  while (cursor) {
    if (cursor.node.id === source.node.id) return false;
    cursor = cursor.node.parent_id
      ? index.get(cursor.node.parent_id)
      : undefined;
  }
  return true;
}

export function keyboardMove(
  source: Entry,
  direction: MoveDirection,
  index: Map<string, Entry>,
) {
  if (!source.placed) return;
  const { siblings, node, index: offset } = source;
  const targetId =
    direction === "out"
      ? node.parent_id
      : siblings[offset + (direction === "down" ? 1 : -1)]?.id;
  const target = targetId ? index.get(targetId) : undefined;
  const relation =
    direction === "up" ? "before" : direction === "in" ? "under" : "after";
  return target && canMove(source, target, relation, index)
    ? ({ target: target.node.id, relation } as const)
    : undefined;
}

export function descendants(node: TreeNode): number {
  return node.children.reduce(
    (count, child) => count + 1 + descendants(child),
    0,
  );
}

export function originalPlacement(entry: Entry): Placement {
  return {
    parent_id: entry.node.parent_id,
    before_id: entry.siblings[entry.index + 1]?.id,
    after_id: entry.siblings[entry.index - 1]?.id,
  };
}

export function structureFailure(error: unknown, t: TFunction) {
  if (!(error instanceof ApiError))
    return new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
  const errors = error.params.errors;
  const types = Array.isArray(errors)
    ? errors.flatMap((item) =>
        item && typeof item === "object" && typeof item.type === "string"
          ? [item.type]
          : [],
      )
    : [];
  if (types.includes("outline_too_deep"))
    return new ApiError(
      error.status,
      "outline_too_deep",
      t("outline:depthLimit"),
    );
  if (types.includes("reference_missing") || error.code === "not_found")
    return new ApiError(
      error.status,
      "reference_missing",
      t("outline:moveTargetGone"),
    );
  if (types.includes("outline_cycle"))
    return new ApiError(
      error.status,
      "outline_cycle",
      t("outline:moveIntoItself"),
    );
  if (error.code === "revision_conflict")
    return new ApiError(
      error.status,
      error.code,
      t("outline:moveChangedElsewhere"),
    );
  if (error.code === "unexpected" && !error.message)
    return new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
  return error;
}

export function nodePath(node: TreeNode, index: Map<string, Entry>) {
  const parts = [node.title];
  let parent = node.parent_id;
  while (parent) {
    const entry = index.get(parent);
    if (!entry) break;
    parts.push(entry.node.title);
    parent = entry.node.parent_id;
  }
  return parts.reverse().join(" › ");
}

export type Filters = {
  text: string;
  state: TreeNode["state"] | "";
  pinned: boolean;
};

export function filterTree(
  nodes: TreeNode[],
  filter: Filters,
  textIndex: Map<string, Entry>,
): TreeNode[] {
  const search = filter.text.trim().toLocaleLowerCase();
  if (!search && !filter.state && !filter.pinned) return nodes;
  function visit(branch: TreeNode[]): TreeNode[] {
    return branch.flatMap((node) => {
      const children = visit(node.children);
      const content = textIndex.get(node.id)?.node ?? node;
      const matches =
        (!filter.state || filter.state === node.state) &&
        (!filter.pinned || node.pinned) &&
        [node.title, content.body, content.purpose].some((text) =>
          text?.toLocaleLowerCase().includes(search),
        );
      return matches || children.length ? [{ ...node, children }] : [];
    });
  }
  return visit(nodes);
}

export function validStretch(start: Entry | undefined, end: Entry | undefined) {
  return Boolean(
    start?.placed &&
    end?.placed &&
    start.siblings === end.siblings &&
    start.index < end.index,
  );
}
