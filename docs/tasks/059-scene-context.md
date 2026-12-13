# Task 059 — Scene writing settings and context preview

> 中文摘要：为场景写作保存独立的设置、文字样本和读者已知信息，按标准与宽幅两种上限组装写作上下文。预览列出实际将发送与裁去的材料，区分正文材料与作者指示，本阶段不调用模型。

**Design:** S2 in [The scene workbench](../design/scene-workbench.md), sections 4, 7, 13 and 16, including D9. Requires Task 056.

**Review:** coordinator review, then architect final review.

## Scope

1. Add revision-checked writing settings with style samples.
2. Assemble scene context in both sizes with the specified cut order, reveal lines, writer-only card view and a text-free manifest. Keep the common blocks stable within a run.
3. Publish a typed context preview of that assembly, including refused sizes. Regenerate the API files and exercise isolation.

## Out of scope

Provider calls, generation, cost estimates and UI.

## Implementation choices

- S2 loads the appendix prompts so the preview can count the system and tool instructions. S3a will use the same prepared blocks when making calls.
- The map is shared across scenes at the same size. A scene that hits the total cap can need another whole-level cut after earlier text gives way.
- The preview counts the serialized blocks in characters and lists cuts without echoing the material. The output caps are 2,048 tokens for approaches and 8,192 for each writer call pending S3a measurements.
