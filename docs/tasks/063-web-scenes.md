# Task 063 — Writing workbench scenes (F-S0)

> 中文摘要：在项目中加入「正文」工作台。作者可新建场、改场名、调整阅读顺序，并保存备场备注、脉络关联、人物、地点和揭示语句。项目的写作设置单独保存，包括文字样本。

**Prerequisites:** F2a, S1b and the S2 writing settings endpoint. Follow [scene workbench](../design/scene-workbench.md), sections 4, 7, 8, 12–14 and 16, and the [visual specification](../design/visual.md).

**Review:** Coordinator review.

## Routes and navigation

| Registered pattern | Navigation area | Order | Label key |
| --- | --- | ---: | --- |
| `/p/:project/scenes/:scene?` | project | 11 | `scenes:navigation` |
| `/p/:project/settings/writing` | — | — | `scenes:writingSettings` |

Use `features/scenes`, the `scenes` namespace and one `keys.ts`. Scene reads use `keys.projectData(projectId, "scenes", "list")` and `keys.projectData(projectId, "scenes", "detail", sceneId)`. Reference lookups use the same resource with `"outline"` and `"cards"` suffixes. Writing settings use `keys.projectData(projectId, "writing")`.

## Scope

1. Put reading order and unplaced scenes in the left column. Create and rename through dialogs. Offer keyboard-accessible moves and preserve selection after a move.
2. Start the plan with notes and fold the scene details. Show outline links, cast, place, point of view, target length and the reveal line when a linked card has a hidden side. Use shared fields, collection, dialogs, the card picker and the established save and discard patterns.
3. Save writing settings with their own revision. Allow named style samples and keep the settings save independent of other project fields.
4. Retain input across validation failures, slow writes, revision conflicts and sign-in expiry. Ask before discarding edits.

## Verification

Exercise loading, empty, populated and failed states, scene order, references, local edits during saves, conflict and recovery, and writing settings. Check keyboard access, input composition and accessibility. Run the Windows checks and an English and Simplified Chinese browser smoke against SQLite at 1366 × 768.

## Follow-ups

F-S1 owns the working draft, scene deletion, restoration and erasure, version history, choosing text and links from outline nodes to scenes. F-S2 owns model runs, comparison, what is sent and cost.
