# Task 045 — Usage and cost

> 中文摘要：在用量页按 UTC 月查看总费用、按密钥和模型分列的费用，以及每次操作的调用明细。页面保留服务端给出的金额和已删除密钥名称，并说明哪些调用费用未知。

**Prerequisites:** [Task 030](030-money-read-models.md), [Task 036](036-web-patterns.md), and section 4.6 of the [frontend design](../design/frontend.md).

**Review:** Coordinator review, then architect final review for the usage API change.

## Screen contract

- Register `/me/usage/:actionId?` as one pattern for the list and selected action. Register `/me/usage` in account navigation at order 30 with `usage:title`, between model keys and account. Use the `usage` locale namespace.
- Use `AccountPage`, `DataTable`, `CollapsibleSection`, `Pagination`, and the shared loading, empty, and error states.
- Define all query keys in the feature's `keys.ts`. The keys are `["account", "usage", "summary", month]`, `["account", "usage", "actions", offset]`, and `["account", "usage", "action", actionId]`.

## Scope

- Select a UTC month and show its total and equal-width tables by key and by provider and model. Display the supplied key labels, including revoked keys. Keep the server's order.
- Page through actions independently of the selected month. Show the selected action's attempts in server order, with model, key, status, usage, latency, and cost.
- Supply each attempt's credential label through the action detail API. Resolve labels in owner-scoped batches, including revoked credentials.
- Display the server's decimal USD strings unchanged. Say how many calls have unknown costs and describe partly known calls in words.
- When the known total is zero and some calls have unknown costs, show only the number of calls with unknown costs.

## Tests required

- Cover loading, empty, loaded, failed loads and retry, month selection, pagination, and action details. Verify keyboard access and automated accessibility checks.
- Verify action detail labels for active and revoked credentials and check owner isolation.
- On Windows run the frozen install, lint, type checks, tests, build, and smoke. Verify both locales against the real server with temporary data at 1366 × 768 and 1920 × 1080 using mouse and keyboard. Capture the main states outside the repository.
