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
- Show candidate headings with their source lines or Word paragraphs. An
  individual line decision overrides the choice applied to all doubtful lines.
  Recompute the preview and bind confirmation to those decisions.
- Confirm in one transaction. Create ordered scenes with chosen imported
  versions and preserve the novel headings, front matter, and continuation
  marks. Remove only untouched scenes and the marks installed by that import.
  Replaying a confirmation returns its current receipt. After removal the
  same file and choices produce a new import with fresh scene IDs.
- Report the blank line used to separate a heading from its text. Keep
  additional author spacing and show the first line with words in the preview.
  Blank-only files are refused.

## Verification

Exercise the import and reader cases in section 14, including each
character-accounting row, legacy encodings, and rejected uploads. Measure a
750,000-character preview, confirmation and removal while saving drafts in
another project.

The opt-in benchmark sends 750,000 body characters in 100 invented chapters
through the HTTP API. The Word fixture has 25,000 short body paragraphs with
three formatted runs each. Run from `server/` with
`INKSTAGE_MANUSCRIPT_BENCHMARK=1` and
`uv run pytest tests/isolation/test_manuscript_import.py -k benchmark -q -s`.
The benchmark verifies successful draft saves and reports their latency.
Set `INKSTAGE_MANUSCRIPT_TRACE=1` to measure the API process's Python allocation
peaks in a separate run.

## Open questions

- The Word part allow-list excludes relationship parts. The report gives the
  destination for an internal link and the relationship identifier for an
  external link.
- Front matter with an edited prefix is preserved when its original range
  cannot be identified. A front-matter-only import records its receipt on
  the existing novel layout.
- A single paragraph with no sentence ending within the version limit is
  split at the limit and the split is reported. The reader refuses text files
  over 250,000 lines and files requiring over 50,000 report findings in full.

## Follow-ups

- Preserve manuscript removal after a project bundle export and re-import.
- Profile the slow Word style-chain and large-entry merge cases from review.
- Run the Word read-back fixture with the production Word exporter when it
  becomes available. The import tests exercise the production plain-text
  exporter.

## Out of scope

Output renderers, the import screen, and model calls.
