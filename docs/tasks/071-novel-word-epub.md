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
| Word package schema | The three review samples pass the ECMA-376 Transitional schemas for the document, styles, settings, content types and relationships. |
| Word 2021 on Windows | The reviewer opened the samples before the compatibility settings change and checked headings, links, spacing, indents and page breaks. Word opened them without a repair prompt. The reviewer also confirmed that compatibility mode 15 preserved the layout. |
| WPS on Windows | Pending coordinator review |
| Word and EPUB in the owner's workflow | Pending owner trial |

For Word and WPS, open the files and check the contents links, heading levels, font, line spacing, page breaks, authored empty lines, and deeper indents. For EPUB, open the file on a phone, follow its contents links, and check the volume and chapter boundaries and the same paragraphs.

The `novel-publication-samples` CI artifact contains short, multi-volume and edge-case books in both formats. To generate them locally from `server/`, run `uv run --locked python -m tests.novel_review_samples <output-directory>`.

## Verification

A Windows render of a loaded 750,000-character snapshot (250 scenes, 60 paragraphs each) took a median of 2.34 seconds for Word and 2.44 seconds for EPUB over three timed runs per format. Separate runs with allocation tracing measured 13.98 MiB and 3.57 MiB of peak additional Python allocations, respectively. These measurements exclude loading the snapshot and running the external validator.

## Open questions

- Word's contents list uses heading links with no page numbers. The `word_chapter_page_break` setting defaults on and controls ordinary chapter breaks. Volume headings retain their own pages when it is off.

## Text handling

All formats preserve tabs and treat U+0085 as a line break. They remove U+0000–U+0008, U+000B–U+000C, U+000E–U+001F, U+007F–U+0084, U+0086–U+009F, U+FFFE and U+FFFF. The report counts the removals by field and scene.
