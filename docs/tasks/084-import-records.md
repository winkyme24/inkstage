# Task 084 — Store manuscript import receipts

> 中文摘要：将书稿导入回执迁入按所有者隔离的独立表，并迁移已有回执。回执不随项目包导出。撤回导入后，从回收站恢复场景时一并恢复其原有章节标记。

**Review:** Coordinator, then architect.

## Scope

- Move import receipts from the novel layout settings to an owned, project-scoped table. Migrate existing active and removed receipts and preserve confirmation retries, import history, and removal behavior. Keep receipts out of project bundles.
- Record the original chapter marks when untouched scenes are moved to the trash by import removal. Restore those marks through the ordinary scene restore action, preserving changes made to the layout after removal.
- Restore the original marks once the recorded neighbours and marks match again. Until then, use ordinary grouping and show the original heading in the restore notice. A continuation also needs its original chapter start.

## Verification

Cover migration and ownership isolation, bundle exclusion, receipt retries after removal, and chapter headings in an export after restoring a removed scene.
