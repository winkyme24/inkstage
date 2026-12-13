import { expect, it } from "vitest";
import { compareRevisionParagraphs } from "../src/features/scenes/revision-paragraphs";

it("counts each exact occurrence and separates replacement, addition and deletion", () => {
  const base =
    "Start\nOld wording\nPier\nMissing\nRepeated\nRepeated\nBell\nFinish";
  const result = "Start\nNew wording\nPier\nRepeated\nBell\nAdded\nFinish";
  expect(compareRevisionParagraphs(base, result)).toEqual({
    marks: [
      "unchanged",
      "rewritten",
      "unchanged",
      "unchanged",
      "unchanged",
      "added",
      "unchanged",
    ],
    rewritten: [1],
    added: [5],
    removed: [3, 5],
  });
});

it("leaves moved paragraphs unchanged and names outer whitespace edits", () => {
  expect(
    compareRevisionParagraphs(
      "First\nSecond\n\nTail",
      "Second\nFirst\n\nTail ",
    ),
  ).toEqual({
    marks: ["unchanged", "unchanged", undefined, "whitespace"],
    rewritten: [3],
    added: [],
    removed: [],
  });
});
