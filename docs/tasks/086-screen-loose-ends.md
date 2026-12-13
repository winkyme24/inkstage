# Task 086 — Screen follow-ups and keyboard pass

> 中文摘要：走查主分支上的页面，用键盘把作者平时要做的事走一遍。优先处理操作后焦点丢失、快捷保存失效、重新登录后的误提示、缩放后难用的求助页，以及不同页面用词不一致的问题。

**Design:** F17 in [Frontend design](../design/frontend.md#13-build-order).

**Review:** Coordinator.

## Scope

- Recheck the screen review follow-ups and the browser entries in [Backlog](backlog.md) against main. Fix the issues that interrupt an author's work and record what is left and why.
- Walk the current screens with the keyboard. Check focus and scroll after actions, Ctrl+S, the Help layout at 150%, and the layout, landmarks, and reading order of Outline, Writing, and Book. Record controls that remain unreachable and distinguish keyboard and accessibility-tree observations from checks that need a screen reader.
- Align the Chinese labels for 脉络, 放进点子池, 审读 and 推演检查 with the existing actions.
- Keep the Chinese author guide in its own pull request. This task covers the screens and their verification.

## Review follow-ups on main

The review baseline was `b36b2e4d`. This branch also includes `4635857f`, which brought scene writing and comparison onto main. The table distinguishes existing behavior, changes in this task, and requests that need work beyond these screen fixes.

| Review | Checked on main | Left and why |
| --- | --- | --- |
| [#78](https://github.com/winkyme24/inkstage/pull/78) Model keys | Enter in an input does not run billed tests. Rejected keys mark the key field, and a successful test gives **Done** primary placement. | Simultaneous model edits and model pricing details need their own data and interaction decisions. Full-width amounts and the timeout copy remain for the keys form. |
| [#79](https://github.com/winkyme24/inkstage/pull/79) Usage | UTC month boundary, partially priced units and actions with no calls are already explained. Input/output pairing now works in either order, and a missing action links back to the list. | Duration units and a dedicated cost column are presentation work. |
| [#81](https://github.com/winkyme24/inkstage/pull/81) Transfer | The node selector has a bounded, searchable list and the file choices explain their purpose. Markdown now warns about hidden card details. | Project file naming, localized export fields and a class of import limit messages need an export format pass. Copy-in-progress navigation and uncertain outcomes merit a dedicated two-window test. |
| [#87](https://github.com/winkyme24/inkstage/pull/87), [#92](https://github.com/winkyme24/inkstage/pull/92), [#104](https://github.com/winkyme24/inkstage/pull/104) Outline | The shared draft hook and the structure shortcuts are in place. Discard follows the draft fields in keyboard order and an internal Tab no longer starts a blur save. | Large-deletion latency and focus under some structural conflict confirmations remain separate from typing and basic navigation. |
| [#89](https://github.com/winkyme24/inkstage/pull/89), [#90](https://github.com/winkyme24/inkstage/pull/90), [#95](https://github.com/winkyme24/inkstage/pull/95) Ideas, account, setup | Carry idea focus to the next surviving row or the result region. Keep the pool's filters and page in the current signed-in session. Checked the account and first-run routes. | Idea verification still needs a supported display schema. The window's exact scroll position is separate from the idea filters and page. |
| [#93](https://github.com/winkyme24/inkstage/pull/93) Project settings | Focus returns to the genre picker; Ctrl+S remains available. The rule editor shows a save in progress as pending. The all-checks hint names 推演检查 and its 审读 scopes. | Server revisions and rule ordering stay out of this screen pass. |
| [#100](https://github.com/winkyme24/inkstage/pull/100) Help | At a zoomed layout width the tree collapses behind a keyboard control above Help. The desktop tree stays on the left. | A screen-reader announcement check needs a real assistive-technology session. |
| [#102](https://github.com/winkyme24/inkstage/pull/102), [#111](https://github.com/winkyme24/inkstage/pull/111) Writing and versions | Scene forms use Ctrl+S, moving a scene returns focus to that row, the list scrolls back to the selected scene, and successful replace/erase actions give focus a stable destination. An active local prose draft suppresses recovery. Version dates and whitespace-only scene name validation are already present. | Direct long-distance placement, deleted-card wording, the long-text difference view, next-scene navigation, style-sample editing and original bundle version numbers need separate scenarios or data changes. |
| [#103](https://github.com/winkyme24/inkstage/pull/103) Cards | Card removal already moves focus to the restore action. The walkthrough checks the card controls. | Resolving relation labels and reopening a draft for a card deleted elsewhere require deliberate deleted-record handling. |
| [#108](https://github.com/winkyme24/inkstage/pull/108), [#110](https://github.com/winkyme24/inkstage/pull/110), [#112](https://github.com/winkyme24/inkstage/pull/112) Adoption and findings | Draft node removal and ordering adoption have useful focus destinations. Text mismatches avoid attributing later outline edits to another window. A finding follow-up distinguishes a new record from an existing one and preserves the retained draft. Ordering receipts already keep adopted counts. | Retained placement reasons and synchronized comparison paging need an adoption-history design. Prompt wording, named idea suggestions and group-only relationships go beyond focus and draft reachability. |
| [#130](https://github.com/winkyme24/inkstage/pull/130) Book | Ctrl+S saves pending layout edits. The report jump is reachable at both narrow and wide widths. The merged screen already covers stable export ranges, saved focus and current-draft recovery. | Returning the opening mark after moving away and back, naming range exports, and showing other-window-only conflict fields remain the reported follow-ups. |

The [browser backlog](backlog.md) also describes visual density, menu type-ahead, draft-cancellation policy and manual screen-reader testing. Those need broader shared-pattern decisions or actual assistive technology. This task does not infer a screen-reader announcement from a browser accessibility tree.

## Keyboard and reading order

The Chromium smoke walkthrough covers sign-in, Projects, Outline, Help, Project settings, Writing and version history, Writing settings, Book, Cards, the idea pool, Import and export, model keys, Usage and Account. The first-run smoke walkthrough covers creating the account, skipping the optional key, opening the first project and adding its first node. Paid operations use the smoke fixtures.

The browser accessibility tree places the outline before the selected editor, the scene title before the working draft, and Book contents before its labelled review panel. Book's jump link reaches the review panel directly. Help fits a 911 × 512 CSS-pixel viewport, which approximates a 1366 × 768 viewport at 150% zoom. The test expands and collapses the tree there using the keyboard.

Menu type-ahead remains unavailable. Opening More and following its links works with the keyboard. The audit covers the author journeys above. It leaves administration, assistive-technology speech, input method composition and native browser zoom for separate verification.
