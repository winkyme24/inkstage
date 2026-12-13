# Task 086 — Screen follow-ups and keyboard pass

> 中文摘要：走查主分支上的页面，用键盘把作者平时要做的事走一遍。优先处理操作后焦点丢失、快捷保存失效、重新登录后的误提示、缩放后难用的求助页，以及不同页面用词不一致的问题。

**Design:** F17 in [Frontend design](../design/frontend.md#13-build-order).

**Review:** Coordinator.

## Scope

- Recheck the screen review follow-ups and the browser entries in [Backlog](backlog.md) against main. Fix the issues that interrupt an author's work and record what is left and why.
- Walk the current screens with the keyboard. Check focus and scroll after actions, Ctrl+S, the Help layout at 150%, and the layout, landmarks, and reading order of Outline, Writing, and Book. Record controls that remain unreachable and distinguish keyboard and accessibility-tree observations from checks that need a screen reader.
- Align the Chinese labels for 脉络, 放进点子池, 审读 and 推演检查 with the existing actions.
- Keep the Chinese author guide in its own pull request. This task covers the screens and their verification.
