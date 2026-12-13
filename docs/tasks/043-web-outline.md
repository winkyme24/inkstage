# Task 043 — Outline editing and drafts

> 中文摘要：实现项目脉络的键盘树、未安放列表、节点编辑与涉及卡片。草稿随输入保存在本机，发生版本冲突时由作者选择保留、舍弃或先复制，退出登录不会清除未保存的内容。

**Prerequisites:** F6 of the [frontend design](../design/frontend.md), B0 revision support, and the shared screen patterns. Follow the [visual specification](../design/visual.md) and [supplement](../design/visual-screens.md).

**Review:** Coordinator review, then architect final review (the draft store).

## Screen contract

- Register one project route `/p/:project`. Its optional `?node=` selection follows the documented outline URL and uses the same mounted screen for the list and selected node.
- Project navigation entry `outline`, order 10, label `outline:navigation`. Feature locale namespace `outline`.
- Own the `outline` project query keys in `src/features/outline/keys.ts`, with a list key and per-node detail keys. The node detail response includes resolved card references.
- Use the shared project page, fields, editor frame, notice, dialog, state and pin markers, folding details and region states.

## Scope

1. Show the placed tree with ARIA and keyboard navigation, the ordered unplaced list, all editable node fields, and the read-only involved cards. Preserve selection, focus, scroll and drafts across node changes. Use the outline layout and folding details from the visual design.
2. Provide a resource- and field-agnostic draft store, including per-tab identity, storage failure reporting and recovery after reload or sign-in. Document its public interface for cards and settings.
3. Have sign-out flush the current account's draft writers and list unsaved drafts before allowing sign-out. Check for unsafe drafts during asset reload and before leaving the document.
4. Save changes with the loaded revision. For a conflict, compare both versions and offer keep mine, keep the current version, or copy mine and keep the current version. Closing the dialog keeps the draft. After deletion, offer to save it as an unplaced node or copy it.
5. Offer the first-node action for an empty outline. Further creation, moving, deletion and card picking have their own tasks.

## Tests and acceptance

- Cover the main screen states, field validation, 2,000-node keyboard navigation, IME, node switches, draft persistence and isolation, storage failures, sign-out, and the three conflict outcomes.
- Run install, lint, type checks, tests, build and browser smoke on Windows. Verify the built app in both interface languages at the two reference sizes using a real local server and temporary sample data.
