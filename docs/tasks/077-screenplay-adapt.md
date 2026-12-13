# Task 077 — Screenplay adaptation

> 中文摘要：用选用的正文改编中文剧本，每次最多十场。保留已付费的输出和来源版本，识别剧本行并提示疑难行，正文改变时提示作者核对。

**Design:** T4 in [Text outputs](../design/text-outputs.md), sections 2 (T5–T7), 7, 9, 11, 14 and the appendix. Requires Tasks 062, 065, 069 and the output tables.

**Review:** coordinator review, then architect final review (prompts and money).

## Scope

1. Adapt up to ten selected scenes from their chosen prose, with the versioned screenplay prompts and the existing payment and recovery rules.
2. Read the stored screenplay form without discarding lines and report doubtful lines.
3. Keep prose and screenplay versions, drafts and choices separate. Track the source prose and the version last checked by the author.
4. Expose the API and verify it with the fake adapter.

## Out of scope

Screenplay file export and the workbench UI.

## Measurement

The invented bridge scene in the fake-adapter test sends 2,680 characters in eight blocks, including nine characters of chosen prose. The adapter reports seven input and five output tokens. At the test catalogue's prices, the stored cost is 12 nano-USD. Those token counts and prices are fixtures. The preview makes no provider request and labels its range as an estimate when measured calls are available.
