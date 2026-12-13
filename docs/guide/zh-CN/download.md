# 在哪里下载 Windows 版？

墨台目前没有公开发布版。是否发布、何时发布，由项目负责人决定。现在可以下载 GitHub 上的项目构建包。下载需要登录 GitHub 账号，构建包通常在 90 天后过期。

1. 登录 GitHub，打开 [Windows 构建包](https://github.com/winkyme24/inkstage/actions/workflows/windows-package.yml)。
2. 点开分支标为 **main**、带绿色对勾的一次构建。
3. 在该页的 **Summary**（摘要）里往下找 **Artifacts**（构建产物），点 **Inkstage-Windows-x64** 下载。
4. 先解压外层下载包。里面还有一个名字带版本号的 Windows ZIP 和一份以 `.sha256` 结尾的校验文件。核对内层 ZIP 的校验值，确认来源后，再完整解压这个 ZIP。

![GitHub 构建摘要中的 Artifacts 区域，下载项名为 Inkstage-Windows-x64](images/windows-artifact.png)

要查校验值，可以在装着内层 ZIP 的文件夹空白处右键，打开终端，运行 `Get-FileHash -Algorithm SHA256 -LiteralPath "内层 ZIP 的文件名"`。把引号里的字换成真实文件名。屏幕上的长串应和 `.sha256` 文件里的第一串字符相同，大小写可以不同。

确认 ZIP 可信后，可在解压前右键点内层 ZIP，选 **属性 → 解除锁定 → 确定**。如果 Windows 提示 **无法验证发布者**，确认来源后点 **运行**。如果是 SmartScreen 提示，点 **更多信息 → 仍要运行**。

解压后请继续 [第一次打开墨台](start.md)。
