# Task 070 — Windows package follow-ups

> 中文摘要：墨台单独保留最近三份升级前备份，从源码或 Docker 启动时显示适用的命令。Windows 包补齐原生依赖的许可说明，预编译 Python，并移除运行时不需要的工具和示例。

**Review:** coordinator review.

## Scope

- Keep three verified pre-upgrade SQLite backups separately from daily retention and document where to find them.
- Have the Windows package supply its launcher filenames and use a neutral warning when another build is open.
- Record libraries bundled inside native wheels and supply missing licence texts where they can be verified.
- Precompile the packaged Python files and remove pip, ensurepip, IDLE, test modules and Tk demos. Compare cold start, file count and ZIP size.
- Exercise the backup folder picker as far as automation allows and document the remaining manual check.
