# Task 099 — Scene context readers

> 中文摘要：让场景工具之外的调用方复用场景上下文，选择区块与缓存边界，按需标注引用和截短内容，并复用修订工具保存工作草稿版本的逻辑。

**Review:** Coordinator review.

## Goal

Give other callers the same owner-scoped scene context and draft snapshot services used by the built-in tools.

## Scope

- Let a caller supply system text, order the standard blocks, append its own blocks and choose the cache boundary. Apply the core limits and cuts to the selected context and count the caller's designated closing blocks as protected content.
- Offer reference labels that resolve through the manifest and mark shortened cards and earlier-text entries in the context. Preserve the existing requests of the built-in tools byte for byte.
- Extract the revise tool's draft snapshot rule and document both service entry points.

## Tests and acceptance

- Compare the requests of all built-in scene tools against the original requests.
- Test selection, order, cache boundary, protected blocks, labels, hidden card fields, cut order and ownership. Check that diagnostics and manifests contain no creative content.
- Check unchanged draft reuse and run the suite on SQLite and PostgreSQL.
