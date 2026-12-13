# Task 064 — Text output tables and bundle v3

> 中文摘要：为小说与剧本加入各自的布局、分组标记和版本选择。移动、删除、排除或恢复场景时，保留其他场景的章节归属并返回相应提示。项目包升级到完整的第三版，仍可导入第一版和第二版。

**Review:** Coordinator review, then architect final review (tables, bundle, grouping rules).

## Scope

Implement T0 in [Text outputs](../design/text-outputs.md), including T1 in section 2 and the relevant rules in sections 5–9, 12 and 14.

- Add one reversible migration for the output layouts and scene adaptations, the second scene format, and version provenance. Preserve owner-scoped foreign keys and the established immutability and erasure rules.
- Store layouts and adaptations through scoped repositories. Keep every version query format-aware and check the format of both kinds of chosen pointer. Apply the T1 transitions with the scene operation and return their notices.
- Freeze project bundle version 3 with layouts, adaptations, both formats and remapped provenance. Preserve import of versions 1 and 2 and keep the dependencies of chosen versions in smaller bundles.

## Verification

Test every T1 transition and its notice, unchanged grouping, format and owner boundaries, migration downgrade and upgrade with rows, and the grouping and bundle cases in section 14. Run the suite and migration checks on SQLite and PostgreSQL.

## Out of scope

Output modules, manuscript import, and model calls.

## Bundle version 3

Layouts carry form-specific settings, marks, and the server's last act record
per scene. The exact reverse restores each recorded mark if all still match.
Bundle import remaps the scene references, reports missing marks and discards
incomplete act records. Each scene carries its prose choice,
format-tagged versions, both drafts, and its screenplay adaptation. The source
and checked version references are remapped with the other version references.
Erased sources travel as identifiers and a report entry. Their text and the
private import identifier are absent.

The screenplay layout carries the script kind, whether narration can become
voice-over, and whether scene numbering restarts in each episode. The defaults
are series, no voice-over and continuous numbering. Its episode word defaults
to `集`. Both forms have a front-matter `note`. The screenplay has separate
`adaptation_notes`, capped at 1,000 characters. Only the adaptation notes
go into the adaptation tool's SCREEN STYLE block, which has a total cap of
2,000 characters for notes and rendered settings together.

Smaller bundles retain the existing protection for versions previously chosen
or carrying an author note. They also retain current adaptation choices and the
prose sources referenced by the screenplay material they keep.
