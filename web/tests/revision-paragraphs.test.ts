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

it("marks the omitted paragraph when the next paragraph was rewritten", () => {
  const base = "钟敲响了。\n她走到回廊尽头。\n“今晚不开船。”\n雨停了。";
  const result = "钟敲响了。\n“今晚绝不开船。”\n雨停了。";
  expect(compareRevisionParagraphs(base, result)).toEqual({
    marks: ["unchanged", "rewritten", "unchanged"],
    rewritten: [1],
    added: [],
    removed: [1],
  });
});

it("uses the softer mark when two neighbours are similarly plausible", () => {
  expect(
    compareRevisionParagraphs("海边的旧门。\n海边的木门。", "海边的红门。"),
  ).toEqual({
    marks: ["possible"],
    rewritten: [0],
    added: [],
    removed: [1],
  });
});

it("does not pair unrelated paragraphs on shared characters in reverse order", () => {
  expect(compareRevisionParagraphs("甲乙丙丁。", "丁丙乙甲。")).toEqual({
    marks: ["added"],
    rewritten: [],
    added: [0],
    removed: [0],
  });
});
