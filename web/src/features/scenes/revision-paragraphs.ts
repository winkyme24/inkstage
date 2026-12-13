export type RevisionMarker = "unchanged" | "rewritten" | "whitespace" | "added";
export type RevisionChanges = ReturnType<typeof compareRevisionParagraphs>;

export function compareRevisionParagraphs(base: string, revision: string) {
  const original = base.split("\n");
  const result = revision.split("\n");
  const matches = new Map<string, { indices: number[]; used: number }>();
  const marks: (RevisionMarker | undefined)[] = Array(result.length);
  const matchedOriginal = new Set<number>();
  const exact: { original: number; result: number }[] = [];
  for (const [index, paragraph] of original.entries()) {
    if (!paragraph.trim()) continue;
    const group = matches.get(paragraph) ?? { indices: [], used: 0 };
    group.indices.push(index);
    matches.set(paragraph, group);
  }
  for (const [index, paragraph] of result.entries()) {
    const group = matches.get(paragraph);
    if (!group || group.used === group.indices.length) continue;
    const originalIndex = group.indices[group.used++]!;
    exact.push({ original: originalIndex, result: index });
    matchedOriginal.add(originalIndex);
    marks[index] = "unchanged";
  }

  // Moved paragraphs keep their exact match. Only matches in reading order
  // anchor the gaps where an unmatched paragraph can have a replacement.
  const tails: number[] = [];
  const previous: number[] = [];
  for (const [index, match] of exact.entries()) {
    let low = 0;
    let high = tails.length;
    while (low < high) {
      const middle = Math.floor((low + high) / 2);
      if (exact[tails[middle]!]!.original < match.original) low = middle + 1;
      else high = middle;
    }
    previous[index] = tails[low - 1] ?? -1;
    tails[low] = index;
  }
  const anchors = [];
  for (let index = tails.at(-1) ?? -1; index >= 0; index = previous[index]!)
    anchors.push(exact[index]!);
  anchors.reverse();
  anchors.push({ original: original.length, result: result.length });

  const rewritten: number[] = [];
  const added: number[] = [];
  const removed: number[] = [];
  let originalStart = 0;
  let resultStart = 0;
  for (const anchor of anchors) {
    const oldGap = [];
    for (let index = originalStart; index < anchor.original; index++) {
      if (!matchedOriginal.has(index) && original[index]?.trim())
        oldGap.push(index);
    }
    let paired = 0;
    for (let index = resultStart; index < anchor.result; index++) {
      if (marks[index] || !result[index]?.trim()) continue;
      const source = oldGap[paired];
      if (source === undefined) {
        marks[index] = "added";
        added.push(index);
      } else {
        marks[index] =
          original[source]?.trim() === result[index]?.trim()
            ? "whitespace"
            : "rewritten";
        rewritten.push(index);
        paired++;
      }
    }
    removed.push(...oldGap.slice(paired));
    originalStart = anchor.original + 1;
    resultStart = anchor.result + 1;
  }
  return { marks, rewritten, added, removed };
}
