# Task 111 — The review screen

> 中文摘要：给任务 110 的逻辑审稿做界面，放在场内第四个标签「审稿」：发起（选哪一版、会发出什么、裁掉了什么、预计花多少和最多花多少）、进行中（可停止）、结果（左边原文、右边意见，引文高亮与意见互相定位）、未发现问题、结果不可用、本场审稿记录、抹掉、导出 Markdown。
>
> **按已批准的视觉规范做。**样稿留下的五个问题，所有者没有另外回答，按以下默认：比稿的版本卡上加「审这一版」；正文里所有未忽略的引文都标出来，没选中的淡一些；「忽略」和「转为规则」合成一个动作；标为已改的意见默认收起；超过 12 000 字只显示提示，不另弹确认。
>
> **如实说话：**用自己的密钥时，结果不可用也可能已经花了钱，界面显示这次的实际费用，不写“不扣费”。意见只是笔记，不是命令：没有红点、没有“处理完才能继续”的进度。

**Design:** this file, on the approved visual direction in [`visual.md`](../design/visual.md) and [`visual-screens.md`](../design/visual-screens.md), the scene workbench of [`scene-workbench.md`](../design/scene-workbench.md) sections 12 to 14, and the shared patterns of [`frontend.md`](../design/frontend.md) section 6. The backend is [Task 110](110-review-logic.md).

**Review:** coordinator. The architect reads the diff where it touches the shared estimate and cost components.

**Depends on:** task 110 merged. It does not wait for Y3 (`extension-points.md` section 15): cost is shown only through the shared components, so Y3's change to them reaches this screen.

A mockup of the nine states was made to the approved visual direction and is handed to the implementer with this task. It is not part of the repository. Where the mockup and this file differ, this file decides.

## 1. Where it lives

- A fourth tab at the top of a scene, after 备场 · 比稿 · 改稿: **审稿** (English: Plan · Compare · Revise · **Review**). It is an ordinary core screen under `web/src/features/`, registered like the other scene screens. It names no feature and makes no request to `/api/features`.
- **Compare cards gain a text action 「审这一版」** ("Review this version") beside the existing actions of a version card. It opens the Review tab with that version selected and starts nothing.
- A line on the transfer screen says that review records are not in the project file and are exported from the Review tab. It is shown always, since this is a core feature, and is separate from the sentence about add-on results.
- The Chinese name is 审稿. The stress test stays 推演检查; the two words are not mixed anywhere in the interface.

## 2. States

### 2.1 Start

- **Which text.** The scene's chosen version is selected by default; any prose version can be picked; "the working draft (saved as a new version first)" is offered when the draft differs from every version. Pending draft edits are saved before their confirmed revision is used for preview and start, as the revise screen does.
- **What goes out, and what was cut**, from the preview route, in the order it is sent: project and rules; the scene's plan; cards of the cast and the place, **stating that character cards go with their hidden side**; outline nodes around the scene; earlier chosen text, with how much of which scene was cut; the next scene's opening; the text under review. It says that style samples are not sent, because the review does not judge style. This reuses the scene send preview; it is not a second implementation.
- **Cost**, through the shared estimate component: what a run usually costs when measurements exist, and the most it can cost, side by side and never only in a tooltip. Under a payer other than the author's own keys the same place shows that payer's quote, with no layout change.
- **Long text.** Above 12 000 characters a notice sits above the material list: a long scene is more easily misread and costs more, and splitting it is suggested. The start button stays enabled and **no extra confirmation is asked**. It states the hard limit of 30 000 characters. A text over the limit, a context that cannot fit, and notes that are too long show the server's refusal with the next action available; nothing paid starts on a refused preview.
- With no usable model key, the screen says so and links to the key screen, as the other scene tools do.

### 2.2 Running

The shared run progress, with **Stop**. It says that the review runs on a fixed version, so editing the draft or reading other scenes does not disturb it. Leaving and returning finds the run again. One run per scene: while one runs, the start panel shows it and offers no second start.

### 2.3 Result with findings

- **Header.** "Based only on the material sent for this review", with one step to the list of what was sent. The counts as stored: how many the model returned, and how many were dropped because their quoted words are not in the text. The run's cost through the shared cost component.
- **Left: the text**, in the version's reading layout with paragraph numbers. **Every finding that is not ignored is marked at its checked position.** The selected finding carries the full highlight; the others are lighter (an underline and a faint tint). Each mark has the number of its card, so marks never depend on colour alone: open is a solid line, selected adds the accent border, fixed is a dashed green line with a tick. Ignored findings are not marked. A finding marked `ambiguous` says that the words occur more than once. Offsets use the UTF-16 units the API provides.
- **Right: the findings**, grouped by severity, hard first, then soft, then minor. Each card shows the kind and severity, the quoted words, the note, the basis, and each reference with its label, the kind of material and its quoted words; a reference whose target is gone shows as no longer available. Clicking a mark selects its card and clicking a card scrolls to its mark; both work from the keyboard.
- **Filtering.** By severity, and by the project's logic rigour: at `low` only hard findings show by default, with a line saying how many lower ones are folded and one step to show all. "Show ignored" brings ignored findings back.
- **Actions on a finding**, as quiet text actions, never a filled primary button:
  - **Mark fixed** — the author's own tick; reversible; nothing is re-checked. **Fixed findings fold into a collapsed group** ("Fixed · n") below the open ones; opening the group shows them with their tick, and each can be reopened.
  - **Ignore** — one action. The card leaves the default list, and in its place a line stays until the author moves on: "Ignored · Undo · Never raise this kind again". The last opens the existing project-rule form pre-filled from the finding, for the author to edit and save; saving creates an ordinary project rule. There is no separate "ignore and turn into a rule" action on the card.
  - **Revise with this note** — opens the existing revise flow on that version with the quoted words and the note as the instruction, for the author to edit before sending. The result is a new version by the existing rules; nothing is overwritten. One finding at a time.
- **After the text changes.** When the reviewed version is no longer the scene's chosen text or equal to the working draft, a notice above the result says the review is about an earlier version. Everything is still shown at its original position; nothing is re-anchored.
- **No pressure.** No count badge on the tab, no progress bar, nothing that requires findings to be handled before choosing a version or exporting.

### 2.4 Result: nothing found

The clean text on the left; on the right a calm confirmation that no logic problem was found, followed by what was and was not checked: earlier chapters that were not sent, and whether a character could know something at this point, are outside this review until the story ledger exists.

### 2.5 Result: unusable

When the output was broken, cut off, or every quote failed the check, the screen says the result could not be used and that nothing invented is shown, and offers to start again. **It shows what the run cost through the shared cost component and does not say the run was free**: with the author's own key the provider may have charged for it.

### 2.6 This scene's reviews

Newest first: time, the version reviewed, status in words (finished with n findings, nothing found, unusable, stopped, interrupted, content erased) and cost in the form every total has: the known sum, with the number of calls whose cost is unknown and the calls under way. Each row opens its result, exports or erases it.

### 2.7 Erase

A confirmation that names what is removed for good (findings, quotes, bases, quoted material) and what stays (the text's versions, cards, the record's counts and cost). Initial focus is on Cancel. An erased run, and a run whose reviewed version was erased, open as a record with its counts and a line that the content was erased.

### 2.8 Export

A preview of the Markdown and a download through the existing ticketed download, never a plain link to `/api`.

## 3. Rules

- Every string is in `web/src/locales/en` and `zh-CN`, in a `review` namespace. API types are generated from the server; no hand-written response types.
- Unsent choices (the selected version, filters, an edited rule or instruction) survive cancellation, a refusal and a draft conflict.
- The layout holds at 1440×900 and 1366×768: in the result the scene list collapses to a single entry point so that text and findings both have room, as in the two-version comparison. At narrow widths text and findings stack, text first.
- Accessibility as `frontend.md` section 11: every action reachable by keyboard, focus visible, marks announced with their number and state, colour never the only signal.
- No scene text, finding or rule text is written to the console or to any log.

## 4. Verification

- Unit tests: marks from UTF-16 offsets on Chinese text, full-width forms and emoji; several marks in one paragraph; grouping, the rigour filter and its folded count; fixed findings collapsed and reopened; ignore, undo and the pre-filled rule; the earlier-version notice; erased runs; the unusable state showing a cost and no "free" wording; cost lines with unknown and under-way calls.
- Browser checks with scripted providers: start from the tab and from a compare card; a long text starts without a second confirmation; a refused preview starts nothing; stop; a result with findings, a clean result and an unusable one; revise with a note produces a new version and leaves the old one; export downloads; erase.
- `lint`, `type-check`, `test` and `smoke` pass. With no extension installed the build makes no request to `/api/features`. The source test that no link or form points at `/api` without a ticket still passes.
- Screenshots of each state of section 2 at 1440×900, and of the result at 1366×768, attached to the PR. They use invented text only.
- **This PR makes the feature available to an author, so it updates both READMEs**: the AI review row becomes available for the logic reviewer, and says that further reviewers are in development. It also adds a page to the author's guide.

## 5. Out of scope

The setting reviewer, the second reviewer and their labels (the header and the cards leave room for one more line and one more mark, and nothing is built for them now); a page of all reviews in a project; reviews in the project file; counting reviews toward the per-scene budget; any balance or price screen.

## Open questions

None from the architect. The five choices in the summary are defaults taken because the owner did not answer; each is a small change if the owner's trial prefers the other way.
