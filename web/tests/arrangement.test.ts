import { expect, it } from "vitest";
import type { TreeNode } from "../src/features/outline/outline-data";
import { compareOrdering } from "../src/features/assist/arrangement";
import type { Move } from "../src/features/assist/arrangement";

function node(id: string, position: number | null, revision = 1): TreeNode {
  return {
    id,
    position,
    revision,
    title: id,
    state: "rough",
    pinned: false,
    children: [],
    created_at: "",
    updated_at: "",
    parent_id: null,
    origin_item_id: null,
  };
}

it("inserts in server order and keeps a dependent move out when its earlier step is omitted", () => {
  const index = new Map(
    [node("first", 1), node("a", null), node("b", null)].map((entry) => [
      entry.id,
      entry,
    ]),
  );
  const a: Move = {
    node_id: "a",
    parent_id: null,
    after_id: null,
    reason: "A",
  };
  const b: Move = { node_id: "b", parent_id: null, after_id: "a", reason: "B" };
  const { before, after } = compareOrdering(index, [a, b], {});
  expect(before.map(({ id }) => id)).toEqual(["first"]);
  expect(after.map(({ id }) => id)).toEqual(["a", "b", "first"]);
  expect(compareOrdering(index, [b], {}).refused).toEqual(
    new Map([["b", "after"]]),
  );
});

it("keeps all hundreds of rows and uses an effective revision restored by undo", () => {
  const placed = Array.from({ length: 300 }, (_, i) => node(`chapter-${i}`, i));
  const moved = { ...node("piece", null, 4), effective_revision: 2 };
  const index = new Map([...placed, moved].map((entry) => [entry.id, entry]));
  const move: Move = {
    node_id: "piece",
    parent_id: null,
    after_id: "chapter-299",
    reason: "End",
  };
  const legal = compareOrdering(index, [move], { nodes: { piece: 2 } });
  expect(legal.before).toHaveLength(300);
  expect(legal.after.at(-1)?.id).toBe("piece");
  expect(
    compareOrdering(index, [move], { nodes: { piece: 1 } }).refused.get(
      "piece",
    ),
  ).toBe("piece");
});
