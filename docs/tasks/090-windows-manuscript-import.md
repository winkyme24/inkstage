# Task 090 — Verify manuscript import in the Windows package

> 中文摘要：在包含中文和空格的路径中解压 Windows 包，用虚构稿件验证纯文本和 Word 的预览、确认和场景读取，以及 Word 和 EPUB 导出。修复打包后的 Word 读取进程的启动和退出问题。

**Review:** coordinator review.

## Scope

- Extend the Windows ZIP acceptance test to preview and confirm invented text and Word manuscripts, read an imported scene from each, and verify the resulting Word and EPUB exports.
- Make the isolated Word reader run with the packaged Python runtime without flashing a console window or leaving a process behind when Inkstage closes.

## Verification

- Run the acceptance test on Windows using the unpacked ZIP in a directory whose path contains Chinese characters and spaces. Report the CI status and ZIP artifact.
- Keep the source installation's manuscript reader tests passing.

## Out of scope

- Changes to manuscript parsing, import or export formats, or the browser interface.
