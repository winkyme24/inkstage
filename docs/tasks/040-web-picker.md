# Task 040 — Searchable card picker

> 中文摘要：提供按类型分组的卡片搜索与多选组件，供脉络节点、卡片关系和场景复用。保留所选顺序和缺失引用，让页面负责搜索请求与存储。

**Prerequisites:** [Task 036](036-web-patterns.md) and the [visual supplement](../design/visual-screens.md).

**Review:** Coordinator review.

## Scope

1. Add a shared picker with plain controlled props for the query, one page of results, the ordered selection and the maximum number of choices. Callers supply search, pagination and optional card creation actions.
2. Group results by card kind and reuse the shared labels. Keep the selected cards and limit visible between search and results. Limit the height of the selected-card list so long selections scroll while results remain reachable. Keep missing selections visible and removable, including when their names are unknown. Callers can supply descriptions to distinguish results with the same name and alias matches.
3. Preserve existing selections when the query, result page or loading state changes. Append new selections in the order chosen, or replace the previous choice in a single-choice picker. Keep creation available when it can replace a single choice. Keep partial Chinese composition out of search and selection actions, limit submitted searches to 200 characters and announce refreshes.
4. Apply the shared paper, search, list, focus and state styles from the supplement. Keep long names readable and paging usable at narrow widths.

## Tests required

- Exercise the outline node cap of 30, relation selection within the API's 50-relation allowance, and a scene caller with its own limit. The scene fixture demonstrates the component contract without specifying a scene API.
- Exercise keyboard selection, removal, focus, composition, caller-driven paging, missing cards, empty results, loading and optional creation in both locales.
- Run frozen install, lint, type checks, tests and production build on Windows, plus the browser smoke suite under the server CSP.

## Out of scope

Product screens, routes, network requests, backend validation and relation editing.
