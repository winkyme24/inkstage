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

The opt-in benchmark sends 750,000 body characters in 25 invented chapters
through the HTTP API. Each confirmation creates 50 scenes. On Windows with
SQLite, other test suites running and Python allocations traced, it recorded:

| File | Preview | Confirm | Python allocation peak, preview / confirm | Concurrent health requests and longest response |
| --- | ---: | ---: | ---: | ---: |
| Plain text | 1.810 s | 19.620 s | 13.5 / 15.9 MiB | 58 requests, 0.595 s |
| Word | 3.046 s | 23.492 s | 5.4 / 5.4 MiB | 75 requests, 0.664 s |

The longest interval between event-loop ticks was 0.122 s. Allocation peaks
measure Python allocations in the test process. Run the benchmark from
`server/` with `INKSTAGE_MANUSCRIPT_BENCHMARK=1` and
`uv run pytest tests/isolation/test_manuscript_import.py -k benchmark -q -s`.

## Open questions

- The Word part allow-list excludes relationship parts. The report gives the
  destination for an internal link and the relationship identifier for an
  external link.
- Front matter placed in the layout remains there when an import's scenes are
  removed. An import containing only front matter has no version on which to
  record its import ID.
- A single paragraph with no sentence ending within the version limit is
  split at the limit and the split is reported. The reader refuses text files
  over 250,000 lines and files requiring over 50,000 report findings in full.

## Follow-ups

- Run the plain-text and Word read-back fixtures with the production exporters
  when they are available. The current fixtures reconstruct the stored marks
  and paragraphs independently.

## Out of scope

Output renderers, the import screen, and model calls.
