# Task 068 — Novel text output

> 中文摘要：通过输出模块注册表提供小说排版、导出前报告和纯文本及 Markdown 导出。保留已选定原文的空行、缩进和作者自拟标题，支持分卷、章节编号及范围导出。

**Prerequisites:** Task 064 and T1 of [Text outputs](../design/text-outputs.md), sections 2, 4, 8, 9, 11 and 14.

**Review:** Coordinator review, then architect final review (registry).

## Scope

- Add the registry and project-bound, read-only output context. Route renderers through the registry.
- Expose revision-checked layout reads and writes, a report without manuscript text, and download metadata with report counts.
- Assemble chosen scene text with the existing grouping rules. Render plain text and Markdown, share Markdown escaping with the workbench, and preserve authored headings and paragraph structure.
- Verify isolation, each report case, numbering and file contents. Measure a 750,000-character export and check that the server can answer another request during rendering.

## Out of scope

Word, EPUB, screenplay rendering, manuscript import, and frontend screens.

## Verification

On Windows, a loaded snapshot of 750,000 characters across 250 scenes rendered
in a median of 0.59 seconds for plain text and 0.28 seconds for Markdown over
three runs each. A Markdown snapshot with long internal runs of spaces took
0.11 seconds across three runs. Separate traced runs measured 5.95, 5.98, and
5.75 MiB of peak additional Python allocations, respectively. These measurements
exclude database reads and the input snapshot. The route test loads 750,000
characters of chosen text and checks that a health request completes while its
export worker is active.

## Open questions

- A range uses one-based chapter positions, including unnumbered chapters. It
  keeps the title and front matter and leaves unplaced scenes for whole-book
  exports. Report counts in the download headers describe the whole book.
- The format registry lists screenplay with no download formats until T5.
- Archive entries with a repeated chapter number carry a numeric suffix.
  Unnumbered chapters use their position in the whole book.
- Export labels follow the project's writing language. Chinese tags use Chinese
  labels and other languages use the English labels currently available.
