# Task 084 — Store manuscript import receipts

> 中文摘要：书稿导入回执独立存放，按所有者隔离，不随项目包导出。撤回导入后，恢复导入场景时检查原分组位置与标记；不符合条件时按普通场景恢复，并在通知和成书中提供原标题。恢复普通相邻场景不会重新检查导入标记。

**Review:** Coordinator, then architect.

## Scope

- Move import receipts from the novel layout settings to an owned, project-scoped table. Migrate existing active and removed receipts and preserve confirmation retries, import history, and removal behavior. Keep receipts out of project bundles.
- Record the original chapter marks when untouched scenes are moved to the trash by import removal. Restore those marks through the ordinary scene restore action, preserving changes made to the layout after removal.
- Retry the recorded marks when a piece of the removed import returns. The recorded neighbours and marks must match, and a continuation needs its original chapter start. Returning an ordinary neighbouring scene does not retry the import marks.
- When a piece returns with ordinary grouping, show the original heading in the restore notice and in Book. Applying an offered heading stages a Book layout edit for the author to save. Clearing or changing the scene's mark discards its offer and any pending automatic restore record.
- Keep the offer across an ordinary delete and restore of a provisional piece. Link imported versions to receipts by receipt, owner and project.

## Verification

Cover migration and ownership isolation, bundle exclusion, receipt retries after removal, and chapter headings in an export after restoring a removed scene.
