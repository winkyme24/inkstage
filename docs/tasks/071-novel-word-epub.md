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
| Word on Windows | Pending coordinator review |
| WPS on Windows | Pending coordinator review |
| Word and EPUB in the owner's workflow | Pending owner trial |

For Word and WPS, open the files and check the contents links, heading levels, font, line spacing, page breaks, authored empty lines, and deeper indents. For EPUB, open the file on a phone, follow its contents links, and check the volume and chapter boundaries and the same paragraphs.
