# Task 104 — Sign-in for an extension's identity

> 中文摘要：允许网页外壳在构建时接入一个扩展提供的登录界面、会话密钥处理、退出操作和可选的登录后步骤。首次设置进度和界面语言按用户保存，由核心接口处理。保留个人版原有的启动流程，并用示例扩展验证切换用户时的数据隔离。

**Design:** [Personal edition](../design/personal-edition.md#2-one-owner-no-sign-in), [Extension points](../design/extension-points.md#12-frontend) and [Frontend](../design/frontend.md#10-extension-points-step-1).

**Review:** Coordinator review.

## Scope and acceptance

- Allow one build-time sign-in registration. It supplies the signed-out screen, session key handling, the labelled account sign-out action and an optional gate before the signed-in shell. Reject duplicate registrations clearly.
- With a registration, the shell uses the extension's sign-in and keeps launcher tokens, shortcut instructions, start-password settings and Lock Inkstage out of the flow. It makes no requests under `/api/local/`.
- Put locale and first-run completion behind authenticated core routes. Keep the personal edition's existing request paths and screens. First run still offers language selection, an optional model key and a first project.
- Exercise return addresses, cache and draft clearing, and account-specific feature and payer answers with the sample frontend overlay and sample server identity.
- Document the registration in extension-points section 12. Real sign-in forms, accounts and roles are outside this task.
