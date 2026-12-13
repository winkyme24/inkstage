# Task 037 — Shared web foundations

> 中文摘要：为并行开发的网页功能提供统一的项目范围、查询键、通知和测试工具。项目内切换条目时保留页面状态和键盘焦点，并记录每个页面都要遵守的规则。

**Prerequisites:** Task 027 (F2a). Follow [the frontend design](../design/frontend.md), especially sections 3, 6 and 12.

**Review:** Coordinator review, then architect final review.

## Scope

1. Wrap project routes in a shared scope that loads the project, supplies it to screens, renders its title, remembers the last opened project and handles missing projects in place.
2. Use the registered route pattern for screen error boundaries and main-region focus.
3. Centralize query keys and give every project-data key the project ID as its first element.
4. Provide screen notifications for saves, failures and adoption with undo. Keep unexpected errors to one notification or in-place message.
5. Share the typed MSW test harness and verify that all core route modules register ungated navigation.
6. Document screen development and the screen rules. Correct the API drift and model error descriptions.
7. Load feature registrations in the locale suite. Give screens a signed-in user hook and use the shared project query for header title changes. Run the browser smoke server on a free port so worktrees can test concurrently.

## Tests required

- Exercise project loading, reuse across screens, not found, header title and last opened.
- Verify navigation from the card list to a selected card preserves typed text and keyboard focus. A different route pattern resets the boundary and moves focus.
- Check project query keys, notification actions and error placement, and core route registration.

## Acceptance criteria

Run the web lint, type checks, tests, build and browser smoke checks. Merge the foundations before dispatching parallel screen tasks.

## Out of scope

Feature screens, the skin, dialogs, Radix primitives and the other shared components in the parallel patterns task.
