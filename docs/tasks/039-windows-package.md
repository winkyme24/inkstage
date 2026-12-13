# Task 039 — Build the portable Windows package in CI

> 中文摘要：在 Windows 持续集成中打包墨台。解压后即可双击启动、备份或重置密码，无需安装 Python、联网或管理员权限。作品与设置保存在用户目录，新旧版本可使用同一份数据。

**Design:** B8 in [frontend design](../design/frontend.md), sections 8, 9.1–9.6 and 13.

**Review:** coordinator review, then architect final review.

## Scope

1. Build a Windows x64 ZIP with embedded Python, locked runtime dependencies, the server, and the built web app. Ship licences and verify the versions and hashes of downloaded inputs.
2. Provide double-click entries for start, backup, restore and password reset through the shared launcher. Include short Chinese and English instructions for starting, stopping, data location, backup, restore, upgrade and the unsigned-download warning.
3. Build and test the ZIP in Windows CI on relevant changes and manual dispatch. Upload an artifact without publishing a release.

## Tests required

- Unpack into a path with Chinese characters and spaces and reach setup with one start. A second start reopens the browser and leaves the original server running.
- Verify that the running console has Quick Edit disabled and that closing it records in-progress work as interrupted.
- In an isolated home, create an account, restart, verify persistence, write a backup, and upgrade from an older program folder. Verify that the program folder holds no user data and the packaged application works offline without a system Python.
- Exercise recovery with real launcher processes. After completed setup, a missing database requires a recovery decision even without a nearby copy. Before completed setup, an interrupted first start can be repeated.
- Try the package on Windows from temporary program and home folders. Report package size, startup time and CI job duration.

## Out of scope

Docker, signing, release publication and network access at runtime beyond user-configured model providers.
