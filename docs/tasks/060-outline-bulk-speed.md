# Task 060 — Batch outline writes

> 中文摘要：把脉络子树的删除、恢复、大批采纳和项目包导入改成批量写入。在 2,000 和 5,000 节点下复测，保留归属、修订、撤销和只追加记录的保护。

**Review:** coordinator review, then architect final review if the repository base changes.

## Baseline on SQLite

One HTTP request per operation on Windows against a temporary migrated SQLite database at main commit `3e3d53b`. Each outline contains ten parts. The target part has 190 descendants, adoption creates 190 siblings, and the bundle contains the full outline. Account setup, database seeding and the fake model response take place outside the measurements. Time includes request handling, database commit and serialization; SQL counts are driver executions, including transaction statements.

| Operation | 2,000 nodes | SQL | 5,000 nodes | SQL |
| --- | ---: | ---: | ---: | ---: |
| List | 0.501 s | 4 | 1.378 s | 4 |
| Delete subtree | 20.135 s | 197 | 46.424 s | 197 |
| Restore subtree | 2.745 s | 197 | 3.270 s | 197 |
| Move subtree | 0.440 s | 9 | 0.712 s | 9 |
| Adopt nodes | 10.281 s | 392 | 16.897 s | 392 |
| Undo adoption | 1.500 s | 199 | 3.386 s | 199 |
| Import outline bundle | 11.456 s | 2,004 | 46.809 s | 5,004 |

## Scope

- Batch outline writes while preserving owner and project scope, subtree order, tombstone grouping, locked transactions and undo behavior.
- Keep the revision increment and equivalence reset in the same update where required. Preserve the established revision rules for visibility changes and undo.
- Add statement-count tests. Use the existing schemas and migrations.
