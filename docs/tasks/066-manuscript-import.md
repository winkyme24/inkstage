# Task 066 — Import an existing manuscript

> 中文摘要：从纯文本、Markdown 或 Word 文件导入已有章节。预览显示解码样本、切分和逐字核对报告，确认后才写入场景与小说布局。撤回导入时，未编辑的场景进入回收站，已经修改的场景保留。

**Review:** Coordinator review, then architect final review (uploads, the author's text).

## Scope

Implement T3 in [Text outputs](../design/text-outputs.md), following decision
T4 and sections 5, 6, 11, and 14.

- Read bounded uploads without dependencies. Self-test the Word XML reader and
  refuse document type declarations. Parse off the event loop without writing
  uploads or reports to disk.
- Preview the decoded sample, chapter choices and character report. Bind the
  confirmation token to the file, project and choices. Require explicit
  acceptance of the exact difference when the character figures disagree.
- Confirm in one transaction. Create ordered scenes with chosen imported
  versions and preserve the novel headings, front matter, and continuation
  marks. Remove only untouched scenes and the marks installed by that import.

## Verification

Exercise the import and reader cases in section 14, including each
character-accounting row, legacy encodings, and rejected uploads. Measure a
750,000-character preview and confirmation and check request responsiveness.

## Out of scope

Output renderers, the import screen, and model calls.
