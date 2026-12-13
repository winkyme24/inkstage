# Task 089 — Screenplay in the web workbench

> 中文摘要：在「剧本」按阅读顺序查看场次和分集，左边读选定正文，右边核对、比稿和改稿。改编一场或接下来最多十场前，先看发送内容、费用预估和预算选择。原文改过时由作者核对，剧本可导出为 Word 或纯文本。

**Design:** F-T3 in [Text outputs](../design/text-outputs.md), sections 7, 10–12 and 14.

**Review:** Coordinator review, with a second reviewer for money and paid text.

## Scope

- Register the project screenplay screen. Show scenes in reading order with episode marks, inclusion and screenplay state. Keep chosen prose read-only and show screenplay lines and doubtful text using the screenplay reader's classification.
- Reuse the writing workbench's compare, history, draft, conflict and choice workflows for the screenplay format. Keep each format's versions, drafts and chosen pointers independent. Let the author check a screenplay against the current chosen prose without generating text.
- Preview adapting one scene or the next ten in reading order. Show which scenes fit, what the model receives, the estimated cost and how scenes at budget will be handled. Reuse run recovery, progress and cancellation, and show each scene's result and actual cost without resubmitting an uncertain start.
- Reuse the book screen's report, settings and export controls for screenplay episodes and Word and plain-text downloads. Export uses existing chosen screenplays.

## Verification

- Use typed API fixtures and invented text for failed loads and saves, changed prose, episode and exclusion controls, format isolation, and a batch with eligible and skipped scenes, an explicit budget choice and individual results.
- Exercise the real workbench and exports through browser smoke with the fake model adapter. Capture the screenplay screens at the two design sizes and at a narrow viewport.
