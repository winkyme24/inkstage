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

it("keeps the later moves attached to the nearest retained sibling", () => {
  const index = new Map(
    [node("first", 1), node("a", null), node("b", null), node("c", null)].map(
      (entry) => [entry.id, entry],
    ),
  );
  const a: Move = {
    node_id: "a",
    parent_id: null,
    after_id: null,
    reason: "A",
  };
  const b: Move = { node_id: "b", parent_id: null, after_id: "a", reason: "B" };
  const c: Move = { node_id: "c", parent_id: null, after_id: "b", reason: "C" };
  const proposals = [a, b, c];
  const { before, after } = compareOrdering(index, proposals, {});
  expect(before.map(({ id }) => id)).toEqual(["first"]);
  expect(after.map(({ id }) => id)).toEqual(["a", "b", "c", "first"]);

  const omitted = compareOrdering(index, proposals, {}, ["b"]);
  expect(omitted.after.map(({ id }) => id)).toEqual(["a", "c", "first"]);
  expect(omitted.placedMoves.get("c")?.after_id).toBe("a");
  expect(omitted.refused.size).toBe(0);

  const edited = compareOrdering(index, proposals, { nodes: { b: 2 } });
  expect(edited.after).toEqual(omitted.after);
  expect(edited.refused).toEqual(new Map([["b", "piece"]]));

  const fromStart = compareOrdering(index, proposals, {}, ["a", "b"]);
  expect(fromStart.placedMoves.get("c")?.after_id).toBeNull();
  expect(fromStart.after.map(({ id }) => id)).toEqual(["c", "first"]);
});

it("keeps a missing parent or a deleted destination as a refusal", () => {
  const index = new Map([
    ["a", node("a", null)],
    ["b", node("b", null)],
  ]);
  const a: Move = {
    node_id: "a",
    parent_id: null,
    after_id: "deleted",
    reason: "A",
  };
  const b: Move = { node_id: "b", parent_id: "a", after_id: null, reason: "B" };
  expect(compareOrdering(index, [a, b], {}).refused).toEqual(
    new Map([
      ["a", "after"],
      ["b", "parent"],
    ]),
  );
  expect(compareOrdering(index, [a, b], {}, ["a"]).refused).toEqual(
    new Map([["b", "parent"]]),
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
