export type RevisionMarker =
  "unchanged" | "rewritten" | "possible" | "whitespace" | "added";
export type RevisionChanges = ReturnType<typeof compareRevisionParagraphs>;

const sampleSize = 32;
const minimumLikeness = 0.36;
const nearbyPairs = [
  [0, 0],
  [1, 0],
  [0, 1],
  [2, 0],
  [0, 2],
  [3, 0],
  [0, 3],
  [4, 0],
  [0, 4],
] as const;

function paragraphForPairing(text: string, index: number) {
  const trimmed = text.trim();
  const letters = Array.from(trimmed.replace(/[^\p{L}\p{M}\p{N}]+/gu, ""));
  const middle = Math.floor(letters.length / 2);
  // Keep continuous pieces so a small edit does not shift every sample.
  const sample =
    letters.length <= sampleSize
      ? letters
      : [
          ...letters.slice(0, 12),
          ...letters.slice(middle - 4, middle + 4),
          ...letters.slice(-12),
        ];
  return { index, trimmed, length: letters.length, sample };
}

type Paragraph = ReturnType<typeof paragraphForPairing>;
type RevisedParagraph = Paragraph & { positions: Map<string, number> };

function revisedParagraph(text: string, index: number): RevisedParagraph {
  const paragraph = paragraphForPairing(text, index);
  const positions = new Map<string, number>();
  for (const [offset, letter] of paragraph.sample.entries()) {
    positions.set(letter, (positions.get(letter) ?? 0) | (1 << offset));
  }
  return { ...paragraph, positions };
}

function likeness(base: Paragraph, revision: RevisedParagraph) {
  if (base.trimmed === revision.trimmed) return 1;
  if (!base.length || !revision.length) return 0;
  const lengthRatio =
    (2 * Math.min(base.length, revision.length)) /
    (base.length + revision.length);
  if (lengthRatio < minimumLikeness) return 0;

  // Bit-parallel longest common subsequence. Each sample fits one 32-bit word.
  let matched = 0;
  for (const letter of base.sample) {
    const candidates = matched | (revision.positions.get(letter) ?? 0);
    matched = candidates & ~(candidates - ((matched << 1) | 1));
  }
  let shared = 0;
  while (matched) {
    matched &= matched - 1;
    shared++;
  }
  if (shared < 2)
    return shared && base.length === 1 && revision.length === 1 ? 0.5 : 0;
  return Math.min(
    (2 * shared) / (base.sample.length + revision.sample.length),
    lengthRatio,
  );
}

function closestPair(
  base: Paragraph[],
  revision: RevisedParagraph[],
  left: number,
  right: number,
) {
  let best:
    { left: number; right: number; score: number; rank: number } | undefined;
  let runnerUp = 0;
  for (const [oldOffset, newOffset] of nearbyPairs) {
    const distance = oldOffset + newOffset;
    // A convincing same-position match only needs checking against its neighbours.
    if (
      distance > 1 &&
      best?.left === left &&
      best.right === right &&
      best.score >= 0.8 &&
      best.rank - runnerUp >= 0.15
    )
      break;
    const oldParagraph = base[left + oldOffset];
    const newParagraph = revision[right + newOffset];
    if (!oldParagraph || !newParagraph) continue;
    const score = likeness(oldParagraph, newParagraph);
    if (score < minimumLikeness) continue;
    const rank = score - 0.035 * distance;
    if (!best || rank > best.rank) {
      runnerUp = best?.rank ?? 0;
      best = { left: left + oldOffset, right: right + newOffset, score, rank };
    } else {
      runnerUp = Math.max(runnerUp, rank);
    }
  }
  if (!best) return undefined;
  return {
    left: best.left,
    right: best.right,
    confident: best.score >= 0.66 && best.rank - runnerUp >= 0.1,
  };
}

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
    const oldGap: Paragraph[] = [];
    const newGap: RevisedParagraph[] = [];
    for (let index = originalStart; index < anchor.original; index++) {
      const paragraph = original[index]!;
      if (!matchedOriginal.has(index) && paragraph.trim())
        oldGap.push(paragraphForPairing(paragraph, index));
    }
    for (let index = resultStart; index < anchor.result; index++) {
      const paragraph = result[index]!;
      if (!marks[index] && paragraph.trim())
        newGap.push(revisedParagraph(paragraph, index));
    }
    let left = 0;
    let right = 0;
    function markAdded(paragraph: Paragraph) {
      marks[paragraph.index] = "added";
      added.push(paragraph.index);
    }
    while (left < oldGap.length && right < newGap.length) {
      const match = closestPair(oldGap, newGap, left, right);
      if (!match) {
        const oldRemaining = oldGap.length - left;
        const newRemaining = newGap.length - right;
        if (oldRemaining >= newRemaining) removed.push(oldGap[left++]!.index);
        if (newRemaining >= oldRemaining) markAdded(newGap[right++]!);
        continue;
      }
      while (left < match.left) removed.push(oldGap[left++]!.index);
      while (right < match.right) markAdded(newGap[right++]!);
      const source = oldGap[left++]!;
      const target = newGap[right++]!;
      marks[target.index] =
        source.trimmed === target.trimmed
          ? "whitespace"
          : match.confident
            ? "rewritten"
            : "possible";
      rewritten.push(target.index);
    }
    while (left < oldGap.length) removed.push(oldGap[left++]!.index);
    while (right < newGap.length) markAdded(newGap[right++]!);
    originalStart = anchor.original + 1;
    resultStart = anchor.result + 1;
  }
  return { marks, rewritten, added, removed };
}
