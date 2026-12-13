# Task 071 — Novel Word and EPUB output

> 中文摘要：将小说导出为 Word 和 EPUB，保留选定正文中的段落、空行和缩进。Word 文件打开即有目录，EPUB 由官方工具校验。

**Prerequisites:** Task 068 and T2 of [Text outputs](../design/text-outputs.md), sections 4, 5, 12 and 14.

**Review:** Coordinator review, then the checks with real reading programs before merge.

## Scope

- Write Word and EPUB from the shared novel plan using the standard library. Use Chinese typography, preserve authored headings, and keep the files reproducible.
- Read the files back in tests. Report characters that XML cannot represent, and measure a 750,000-character export.
- Validate three invented samples with the pinned official EPUBCheck release in CI and publish the sample files as CI artifacts.

## Recorded checks

| Check | Evidence |
| --- | --- |
| Automated read-back and official EPUBCheck | CI |
| Word on Windows | Desktop automation could not start Word (COM error `0x80080005`). Pending the coordinator's interactive check. |
| WPS on Windows | Pending coordinator review |
| Word and EPUB in the owner's workflow | Pending owner trial |

For Word and WPS, open the files and check the contents links, heading levels, font, line spacing, page breaks, authored empty lines, and deeper indents. For EPUB, open the file on a phone, follow its contents links, and check the volume and chapter boundaries and the same paragraphs.

The `novel-publication-samples` CI artifact contains short, multi-volume and edge-case books in both formats. To generate them locally from `server/`, run `uv run --locked python -m tests.novel_review_samples <output-directory>`.

## Verification

A Windows render of a loaded 750,000-character snapshot (250 scenes, 60 paragraphs each) took a median of 2.34 seconds for Word and 2.44 seconds for EPUB over three timed runs per format. Separate runs with allocation tracing measured 13.98 MiB and 3.57 MiB of peak additional Python allocations, respectively. These measurements exclude loading the snapshot and running the external validator.

## Open questions

- Word's contents list uses heading links with no page numbers. The `word_chapter_page_break` setting defaults on and controls ordinary chapter breaks. Volume headings retain their own pages when it is off.
- The report counts disallowed controls and the two XML noncharacters for every output format. Tabs and line ends remain.
