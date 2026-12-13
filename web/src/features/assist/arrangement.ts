import type { components } from "../../api/schema";
import type { NodeIndex } from "./adoption-data";

type Schema = components["schemas"];
export type Ordering = Schema["Ordering"];
export type Move = Ordering["moves"][number];
type Refusal = "piece" | "parent" | "after" | "depth";
type Row = { id: string; title: string; depth: number; move?: Move };

export function moveKey(move: Move) {
  return "gap" in move ? move.gap : move.node_id;
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export function compareOrdering(
  index: NodeIndex,
  moves: Move[],
  manifest: Schema["RunDetail"]["manifest"],
) {
  const revisions = record(manifest.nodes);
  const originalParents = record(manifest.placed);
  const parents = new Map<string, string | null>();
  const titles = new Map<string, string>();
  const lists = new Map<string | null, string[]>();
  for (const node of index.values()) {
    titles.set(node.id, node.title);
    if (node.position === null) continue;
    parents.set(node.id, node.parent_id);
    const siblings = lists.get(node.parent_id) ?? [];
    siblings.push(node.id);
    lists.set(node.parent_id, siblings);
  }
  const placedMoves = new Map<string, Move>();
  function flatten(parent: string | null, depth: number): Row[] {
    return (lists.get(parent) ?? []).flatMap((id) => [
      { id, title: titles.get(id) ?? "", depth, move: placedMoves.get(id) },
      ...flatten(id, depth + 1),
    ]);
  }
  const before = flatten(null, 0);
  const refused = new Map<string, Refusal>();
  const changed = new Set<string>();
  const changedRevision = (id: string) => {
    const node = index.get(id);
    return (
      typeof revisions[id] === "number" &&
      revisions[id] !== (node?.effective_revision ?? node?.revision)
    );
  };

  for (const move of moves) {
    const id = moveKey(move);
    const { parent_id: parent, after_id: after } = move;
    const piece = index.get(id);
    if (
      !("gap" in move) &&
      (!piece ||
        piece.position !== null ||
        changedRevision(id) ||
        parents.has(id))
    ) {
      refused.set(id, "piece");
      continue;
    }
    for (const reference of [parent, after]) {
      if (
        reference &&
        Object.hasOwn(originalParents, reference) &&
        index.has(reference) &&
        (changedRevision(reference) ||
          parents.get(reference) !== originalParents[reference])
      )
        changed.add(reference);
    }
    if (
      parent &&
      (!parents.has(parent) || "gap" in (placedMoves.get(parent) ?? {}))
    ) {
      refused.set(id, "parent");
      continue;
    }
    if (after && (!parents.has(after) || parents.get(after) !== parent)) {
      refused.set(id, "after");
      continue;
    }
    let depth = 1;
    for (
      let ancestor = parent;
      ancestor;
      ancestor = parents.get(ancestor) ?? null
    )
      depth++;
    if (depth > 4) {
      refused.set(id, "depth");
      continue;
    }
    const siblings = lists.get(parent) ?? [];
    // A null reference starts the sibling list, including after an earlier move.
    siblings.splice(after ? siblings.indexOf(after) + 1 : 0, 0, id);
    lists.set(parent, siblings);
    parents.set(id, parent);
    placedMoves.set(id, move);
    if ("gap" in move) titles.set(id, move.title);
  }
  return {
    before,
    after: flatten(null, 0),
    refused,
    changed,
    placedMoves,
    titles,
  };
}
export function orderingCounts(moves: Iterable<Move>) {
  let pieces = 0;
  let gaps = 0;
  for (const move of moves) {
    if ("gap" in move) gaps++;
    else pieces++;
  }
  return { pieces, gaps };
}
