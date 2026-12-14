# Task 095 — Request protections

> 中文摘要：保留邮箱登录，在路由匹配前检查主机、来源和浏览器请求元数据。通过一次性票据保留浏览器的文件下载方式，并让应用外壳通过核心接口获取当前用户。

**Design:** First half of P2 of [Personal edition](../design/personal-edition.md), sections 2, 3 and 8, and [Extension points](../design/extension-points.md), sections 2, 11 and 12.

**Review:** Coordinator review, then architect final review.

## Goal

Put the request protections and frontend interfaces in place before the local-owner sign-in changes.

## Scope

- Check the Host before routing. On API requests, reject cross-site fetch metadata and require an allowed Origin for unsafe methods.
- Issue short-lived, single-use browser download tickets for a specific session and export. Keep downloads browser-managed and keep tickets out of logs.
- Expose a core current-user read for the shell. Keep the email account details and forced password changes with the existing identity.
- Extend the identity boundary source test and document the read-only user resolution contract.

## Tests

- Exercise loopback, development and proxy requests, missing or mismatched Origins, and cross-site requests to the API and to pages.
- Check the route table for writes on safe methods and the frontend source for unticketed API links or forms.
- Check ticket expiration, replay, session and resource binding, and that a replacement identity can use the core current-user route.

## Acceptance

Existing email sign-in, setup, launcher checks and browser exports keep working. Refused requests get localized messages.

## Out of scope

The local owner, session key, launcher token, start password, first-run flow and removal of roles.
