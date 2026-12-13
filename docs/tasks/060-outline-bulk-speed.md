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

## Results on SQLite

Repeated the same HTTP measurements with the batched implementation. These are single observations on a shared Windows host. The list still sends the full outline and used four SQL executions in both runs.

| Operation | 2,000 nodes | SQL | 5,000 nodes | SQL |
| --- | ---: | ---: | ---: | ---: |
| List | 1.132 s | 4 | 1.884 s | 4 |
| Delete subtree | 0.169 s | 10 | 0.157 s | 10 |
| Restore subtree | 0.467 s | 8 | 1.325 s | 8 |
| Move subtree | 0.131 s | 10 | 0.194 s | 10 |
| Adopt nodes | 0.693 s | 14 | 1.652 s | 14 |
| Undo adoption | 0.413 s | 10 | 1.416 s | 10 |
| Import outline bundle | 2.182 s | 6 | 5.203 s | 9 |

Deletion reads descendants in levels and only looks up siblings of the deletion root. Restore and undo use scoped multi-row updates. Bulk adoption allocates a sibling range in one pass. Arrange applies its validated sequence to an in-memory sibling order and writes the final placements in batches. Bundle import writes parent-first nodes and batches its other records, including append-only card revision inserts. The serializer validates each node once before building the response.

The default tests check SQL budgets for the public operations, including a mixed bundle and an Arrange adoption that fills a tight sibling interval, plus transaction rollback for both owner and project scope. Set `INKSTAGE_OUTLINE_BENCHMARK=1` and run `uv run pytest -s tests/isolation/test_outline_bulk_speed.py` from `server/` to include the full-size cases.

## Ordering after review

Batch creation gives undated rows distinct ascending UTC timestamps, ending at the write time. Explicit dates stay intact. When imported records have equal dates and fresh IDs, their IDs preserve the file order used by the repository's tie-break. Bundle tests freeze the clock and round-trip cards, rules, ideas, scene cast, outline links and scene versions. Outline nodes use placement order in the tree. Assist items still use their explicit item position. Adoption and undo keep existing creation times.

An adopted group occupies evenly spaced positions within its gap. A restored node with an old position can land at a different point among nodes added while it was deleted. Later restores can follow that new order. Undo can report an already-kept node as edited if its position matches again. The editor renders the resulting order and keeps the same work and revision history. Placement and portable bundles carry the numeric position keys.
