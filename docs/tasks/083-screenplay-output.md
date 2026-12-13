# Task 083 — Screenplay output

> 中文摘要：通过输出模块导出 Word 和纯文本剧本，保留原文和存疑行，按场景行编号并按集编排。导出前提示未改编、原文变更、未完成和分行存疑的场次。

**Review:** Coordinator review.

## Scope

- Build T5 of [Text outputs](../design/text-outputs.md), reusing the novel's heading and Word infrastructure. Use the screenplay reader and its owner-scoped cast names and aliases for both export and scene detail.
- Include front matter, episode marks, scene-line numbering, speaker lists, and the screenplay report. Publish supported formats through the existing registry.
- Apply the server follow-ups from [PR #127](https://github.com/winkyme24/inkstage/pull/127) for erased previous screenplay text, per-scene run outcomes, handwritten versions, and model role selection.

## Tests

Read back both formats from invented scripts and exercise report and export isolation. Use the fake provider for adaptation behavior.
