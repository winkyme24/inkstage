# Task 044 — Web model keys

> 中文摘要：在网页上添加、编辑、更换和删除模型密钥，分别测试快档和强档，并说明无法读取的密钥、未定价的模型及月度限额。

**Prerequisites:** B5, B6, F2a and [shared web patterns](036-web-patterns.md). Follow [frontend design](../design/frontend.md), sections 4.5, 5, 6, 11 and 12, and the [visual supplement](../design/visual-screens.md).

**Review:** Coordinator review only.

## Scope

1. Register `/me/keys/:credential?` as one pattern. Add the ungated account navigation entry at order 20 using `keys:title`. Use the `keys` locale namespace and put query keys in the feature's `keys.ts`: `[userId, "credentials", offset]` for pages and `[userId, "presets", locale]` for suggestions. Use the shared account page, table, pagination, fields, dialogs, notices and region states.
2. Show masked keys, provider and compatible address, tier models, priority, cap and status. Support preset suggestions, editing, enabling, disabling, replacement and confirmed revocation. Show preset notes as returned. A missing tier model reads as unset. Explain the effects of unpriced models and costs the server could not measure.
3. Save before testing. Test fast then strong with bounded calls on explicit author action. Report each result and its measured or unknown cost. Skip the second test after key rejection. Keep the existing provider and base URL fixed. Keep plaintext only in the password field and the save request. Export `CredentialForm` from the feature's `public.ts` for F3.

## Tests required

- Cover loading, empty, loaded, load errors and failed saves with typed API fixtures and automated accessibility checks. Exercise keyboard operation and IME composition.
- Verify save and test ordering, provider errors, second-test suppression after key rejection, independent results, replacement, unreadability, pricing and cap warnings.
- Run frozen install, lint, type checks, tests, build and smoke on Windows. Use the built screen against a temporary real server in both languages at 1366 × 768 and 1920 × 1080. Use invented samples and no real provider calls.

## Out of scope

Setup screens, a free-form playground, backend changes and the backlog.
