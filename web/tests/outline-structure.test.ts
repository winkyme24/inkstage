import { describe, expect, it } from "vitest";
import type { TreeNode } from "../src/features/outline/outline-data";
import {
  readOutlineSelection,
  selectionAnchor,
  writeOutlineSelection,
} from "../src/features/outline/selection";
import {
  canMove,
  descendants,
  filterTree,
  indexOutline,
  keyboardMove,
  near,
  validStretch,
} from "../src/features/outline/structure";

function node(
  id: string,
  parent: string | null = null,
  children: TreeNode[] = [],
): TreeNode {
  return {
    id,
    parent_id: parent,
    children,
    title: id,
    position: 1,
    state: "rough",
    pinned: false,
    revision: 9,
    origin_item_id: null,
    created_at: "",
    updated_at: "",
  };
}

const root = node("First", null, [
  node("Branch", "First", [node("Scene", "Branch", [node("Beat", "Scene")])]),
  {
    ...node("Next", "First"),
    body: "Rain under the platform",
    pinned: true,
    state: "open",
  },
]);
const other = node("Second");
const index = indexOutline({
  tree: [root, other],
  unplaced: [{ ...node("Draft"), position: null }],
});
const get = (id: string) => index.get(id)!;

describe("outline structure", () => {
  it("checks subtree depth and rejects a move through its own descendants", () => {
    expect(descendants(root)).toBe(4);
    expect(canMove(get("First"), get("Scene"), "under", index)).toBe(false);
    expect(canMove(get("Second"), get("Beat"), "under", index)).toBe(false);
    expect(canMove(get("Branch"), get("Second"), "under", index)).toBe(true);
    expect(canMove(get("Draft"), get("Beat"), "after", index)).toBe(true);
  });

  it("uses the actual sibling anchors for keyboard motion", () => {
    expect(keyboardMove(get("Next"), "up", index)).toEqual({
      target: "Branch",
      relation: "before",
    });
    expect(keyboardMove(get("Branch"), "down", index)).toEqual({
      target: "Next",
      relation: "after",
    });
    expect(keyboardMove(get("Next"), "in", index)).toEqual({
      target: "Branch",
      relation: "under",
    });
    expect(keyboardMove(get("Branch"), "out", index)).toEqual({
      target: "First",
      relation: "after",
    });
    expect(keyboardMove(get("First"), "out", index)).toBeUndefined();
    expect(near(get("Next"), "after")).toEqual({
      parent_id: "First",
      after_id: "Next",
    });
  });

  it("matches body text while retaining ancestors and enforcing state and pin filters", () => {
    const filtered = filterTree(
      [root, other],
      { text: "RAIN", state: "open", pinned: true },
      index,
    );
    expect(filtered.map(({ id }) => id)).toEqual(["First"]);
    expect(filtered[0]?.children.map(({ id }) => id)).toEqual(["Next"]);
    expect(
      filterTree(
        [root],
        { text: "RAIN", state: "rough", pinned: false },
        index,
      ),
    ).toEqual([]);
  });

  it("only makes an ordered sibling span and preserves the editor in the URL", () => {
    expect(validStretch(get("Branch"), get("Next"))).toBe(true);
    expect(validStretch(get("Next"), get("Branch"))).toBe(false);
    expect(validStretch(get("Next"), get("Scene"))).toBe(false);
    const params = writeOutlineSelection(
      new URLSearchParams("node=Next&run=sample"),
      {
        kind: "span",
        parentId: "First",
        afterId: "Branch",
        beforeId: "Next",
      },
    );
    expect(params.get("node")).toBe("Next");
    expect(params.get("run")).toBe("sample");
    expect(selectionAnchor(readOutlineSelection(params))).toEqual({
      parent_id: "First",
      after_id: "Branch",
      before_id: "Next",
    });
  });
});
