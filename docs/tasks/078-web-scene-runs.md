# Task 078 — Scene runs and version comparison (F-S2)

> 中文摘要：在备场查看会送出的材料和费用估算，再请写手给写法或写版本。写作途中可以阅读已到的文字，完稿后并排比稿，把选中的段落放进工作稿。达到预算时，按服务端给出的金额询问作者。

**Prerequisites:** F-S1, F8 and S3b. Follow [scene workbench](../design/scene-workbench.md), sections 4–6, 12–14 and 16.

**Review:** Coordinator review, followed by a second review for money and paid text.

## Routes and navigation

Keep the registered `/p/:project/scenes/:scene?` pattern, project navigation order 11, and the `scenes:navigation` label. Compare and the live run are views of the selected scene. Use the `scenes` locale namespace.

Reuse the shared run poller, action and confirmation dialogs, manuscript and draft editor, and status feedback. Keep keys in `features/scenes/keys.ts` under `keys.projectData(projectId, "scenes", ...)` for scene run history, run detail, and version data. The existing draft and version key families remain in use.

## Scope

1. Preview what a run sends, cuts, and may cost before requesting approaches or versions. Show server estimates, unknown costs, confirmed spend and the budget question with the server's proposed limit.
2. Follow a run across reloads and uncertain responses, with duplicate submissions guarded. Present its progress, arriving text, finished or unfinished versions, and actual cost. Keep arriving text separate from the draft.
3. Compare versions and their remarks. Bring a single paragraph into the draft at the cursor or at the end, with undo and confirmed draft saves before dependent actions.

## Verification

Use scripted fake-provider results for streamed text, partial results, budget confirmation, and known and unknown cost. Test duplicate and uncertain submission across windows and reloads, paragraph insertion and undo, and the real browser workbench in both languages.

## Follow-ups

F-S3 owns revise, continue, and the marks for unchanged paragraphs.
