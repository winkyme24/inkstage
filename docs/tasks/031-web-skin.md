# Task 031 — Web skin (F2c)

> 中文摘要：将已选定的暖纸、深梅色顶栏和原创灯塔封面应用到现有前端外壳。补齐无需数据的通用标记、方案卡、冲突提示与折叠侧栏，并在两种桌面尺寸下核对外观和键盘操作。

**Prerequisites:** [Task 027](027-web-shell.md) and the [approved visual specification](../design/visual.md). Follow F2c in [the frontend design](../design/frontend.md#13-build-order).

**Review:** Coordinator review.

## Scope

1. Define the approved tokens and document defaults, then skin the shell's sign-in, password change, header, navigation, loading, empty and error states, fields, buttons, notices and focus outlines.
2. Add reusable state marks, a pin, an option card frame, a conflict notice and a folding right column. Keep these pieces independent of project data.
3. Serve the original lighthouse as a local SVG and reuse it on both account forms. Keep the Task 027 CSP and use the specified system font stacks without shipping fonts.

## Tests required

- Cover each shared piece and preserve the existing shell behavior tests.
- Check contrast, keyboard focus and natural wrapping. Verify the folding threshold on both sides of 1300 CSS pixels.
- Run the frozen lockfile install, lint, type checks, tests and build on a clean Windows checkout. Capture both account forms and the shared pieces at 1366 × 768 and 1920 × 1080.

## Acceptance criteria

The shell follows the approved visual specification at both desktop sizes. Shared pieces are accessible and use visual tokens. Review evidence stays outside the repository. CI passes once the PR opens.

## Out of scope

The outline, continuation, model-key setup, and any new product flow.
