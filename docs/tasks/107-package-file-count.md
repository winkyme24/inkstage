# Task 107 — Reduce the Windows package file count

> 中文摘要：按依赖清点 Windows 便携包，移除运行时不读取的文件，把可直接从压缩包导入的服务端模块打包。保留许可、迁移、提示词和语言资源，并用 CI 对比文件数、包大小、解压和首次启动时间。

**Review:** Coordinator review.

## Scope and acceptance

- Inventory the portable ZIP by package. Remove unused runtime payload files while preserving required licences and resources.
- Archive server modules where the launcher and filesystem-backed resources can still load normally. Target about 2,500 files and explain the headroom in the file limit.
- Run Windows package acceptance and compare file count, ZIP size, Explorer extraction and first start on the CI runner.
