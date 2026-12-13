# Task 051 — Cards screen

> 中文摘要：作者可按类别搜索、分页查看和编辑卡片。人物的公开与隐藏资料并排。卡片支持草稿、修订冲突处理、历史版本和回收站。

**Design:** F12 in [frontend design](../design/frontend.md), sections 4.2, 5, 6, 11 and 12, and the [shared screen specification](../design/visual-screens.md#卡片).

**Review:** coordinator review only.

## Scope

- Register `/p/:project/cards/:card?` as one project route. Navigation entry `cards` follows Outline at order 20 and uses `cards:navigation`. The locale namespace is `cards`.
- Keep the five searchable kind groups and their pages mounted across card selection. Use `keys.projectData(id, "cards", "list", kind, search)`, `"detail", card`, `"history", card` and `"revision", card, revision`. Use the `"trash", "cards"` project key for paged deleted cards.
- Use the shared draft store, conflict dialog, card picker, field, confirmation, error and paging patterns. Card drafts hold changed fields and the revision they started from. Use the card APIs for create, update, delete, deletion restore and version restore.
- Accept an optional revision on the existing delete and deletion-restore endpoints. The cards screen always supplies it, and earlier clients can continue using the same endpoints.
- Show the public and hidden parts together, and include relations, provenance, sources and extra fields where the API supports them. Preserve missing links. Keep failures beside the action or inside its dialog.

## Saving drafts

The shared drafted-record hook keeps edits on this device as they are typed. Save or Ctrl+S sends the changed card fields and its revision. The revision note goes with the change it describes. Switching cards or signing out leaves a draft, including an unfinished new card or row. An uncertain creation is held for review so a second Save cannot silently create a duplicate.

## Tests required

- Cover the card list and editor states, paging, keyboard access, drafts across selection and reload, revision conflicts, history and recovery.
- Run the web checks and browser smoke tests. Compare the real screen with the approved design at both desktop acceptance sizes in English and Simplified Chinese.

## Out of scope

Other feature screens and changes to model behaviour.

## Open questions

The visual supplement depicts a whole-card secrecy checkbox on characters. The story-layer design and server reserve that flag for lore, so the editor gives characters their hidden fields and shows the checkbox on lore cards. The server also reserves provenance and source entries for lore.
