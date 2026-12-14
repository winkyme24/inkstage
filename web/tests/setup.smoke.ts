import { expect, test } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { enter, tabTo } from "./support/smoke-keyboard";
import { smokeLaunchUrl } from "./support/smoke-session";

test.use({ locale: "zh-CN", viewport: { width: 1920, height: 1080 } });

test("starts in an empty installation and creates the first outline node", async ({
  page,
}) => {
  const origin = process.env.INKSTAGE_SETUP_SMOKE_ORIGIN;
  if (!origin) throw new Error("First-run smoke server is unavailable.");
  const launch = await smokeLaunchUrl(page.request, origin);
  const token = new URL(launch).hash.slice("#token=".length);
  const output = process.env.INKSTAGE_SETUP_SCREENSHOTS;
  if (output) await mkdir(output, { recursive: true });

  async function capture(name: string) {
    if (output) await page.screenshot({ path: join(output, name + ".png") });
  }

  async function chooseInterface(locale: "en" | "zh-CN", heading: string) {
    await page
      .getByRole("radio", { name: locale === "en" ? "English" : "简体中文" })
      .check();
    await page.getByRole("button", { name: /^(继续|Continue)$/u }).click();
    await expect(
      page.getByRole("heading", { name: heading, exact: true }),
    ).toBeVisible();
  }

  const violations: string[] = [];
  page.on("pageerror", (error) => violations.push(error.name));
  page.on("console", (message) => {
    if (
      /content security policy|securitypolicyviolation/iu.test(message.text())
    )
      violations.push("CSP");
  });
  await page.route("**/*", async (route) => {
    const address = new URL(route.request().url());
    if (
      address.origin !== origin ||
      address.pathname === "/api/playground/generate"
    ) {
      violations.push("Unexpected request");
      await route.abort();
    } else {
      await route.continue();
    }
  });
  await page.goto(launch);
  const heading = page.getByRole("heading", { name: "欢迎来到墨台" });
  await expect(heading).toBeFocused();
  await expect(heading).toHaveCSS("outline-style", "none");
  await expect(page.getByRole("radio", { name: "简体中文" })).toBeChecked();
  await page.getByRole("radio", { name: "English" }).check();
  await expect(
    page.getByRole("heading", { name: "Welcome to Inkstage" }),
  ).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await page.getByRole("radio", { name: "简体中文" }).check();
  await expect(heading).toBeVisible();
  await expect(
    page.getByRole("button", { name: "继续", exact: true }),
  ).toBeEnabled();
  expect(new URL(page.url()).hash).toBe("");
  expect(
    await page.evaluate(
      (value) =>
        [localStorage, sessionStorage].some((storage) =>
          Object.values(storage).some((entry) => entry.includes(value)),
        ),
      token,
    ),
  ).toBe(false);
  await capture("zh-interface-language");
  await chooseInterface("zh-CN", "添加模型密钥");
  const key = await page.evaluate(() =>
    localStorage.getItem("inkstage:session-key"),
  );
  expect(key).toBeTruthy();
  const headers = { Origin: origin, "X-Inkstage-Session-Key": key! };
  const authenticated = await page.request.get(origin + "/api/current-user", {
    headers,
  });
  expect(authenticated.status()).toBe(200);
  if (output) {
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.getByLabel("服务").selectOption("openai_compatible");
    await page.getByLabel("接口地址").fill("https://127.0.0.1:9/v1");
    await capture("zh-compatible-key");
    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.getByLabel("模型密钥").fill("invented-setup-smoke-key");
    await page.getByLabel("快档模型").fill("sample-fast");
    await page.getByLabel("强档模型").fill("sample-strong");
    const endpoint = "**/api/playground/generate";
    await page.route(endpoint, async (route) => {
      const { model } = route
        .request()
        .postDataJSON() as components["schemas"]["PlaygroundInput"];
      if (model === "sample-fast") {
        const result = {
          action_id: "00000000-0000-4000-8000-000000000030",
          call_id: "00000000-0000-4000-8000-000000000031",
          cost_usd: "0.0001",
          stop_reason: "end",
          text: "OK",
          usage: null,
        } satisfies components["schemas"]["PlaygroundOutput"];
        await route.fulfill({ json: result });
      } else {
        await route.fulfill({
          status: 422,
          json: {
            error: {
              code: "ai.invalid_request",
              message: "示例请求未被接受。",
              params: {},
            },
          },
        });
      }
    });
    await page.getByRole("button", { name: "保存并测试" }).click();
    await expect(page.getByText(/通过 · \$0\.0001/u)).toBeVisible();
    await expect(
      page.getByText("可以继续，未通过的档位稍后再试。"),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "先跳过" })).toHaveCount(0);
    await capture("zh-model-results");
    await page.setViewportSize({ width: 1366, height: 768 });
    await capture("zh-model-results-1366");
    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.unroute(endpoint);
    const credentials = await page.request.get(origin + "/api/me/credentials", {
      headers,
    });
    const [fixture] =
      (await credentials.json()) as components["schemas"]["CredentialOutput"][];
    expect(fixture?.id).toBeTruthy();
    expect(
      await page.request.delete(origin + "/api/me/credentials/" + fixture!.id, {
        headers,
      }),
    ).toBeOK();
    await page.reload();
    await chooseInterface("zh-CN", "添加模型密钥");
  }
  await expect(page.getByLabel("服务")).toBeFocused();
  await enter(page, page.getByRole("button", { name: "先跳过" }));
  await expect(page.getByText("已跳过", { exact: true })).toBeVisible();

  await expect(
    page.getByRole("heading", { name: "第一个项目", exact: true }),
  ).toBeVisible();
  const projectName = page.getByLabel("项目名称");
  if (output) {
    await projectName.fill("纸桥来信");
    await capture("zh-project-after-skip");
    await page.setViewportSize({ width: 1366, height: 768 });
    await capture("zh-first-project-1366");
    await page.setViewportSize({ width: 1920, height: 1080 });
  }
  if (!(await projectName.inputValue())) {
    await tabTo(page, projectName);
    await page.keyboard.insertText("纸桥来信");
  }
  await capture("zh-first-project");
  if (output) {
    await page.getByRole("button", { name: "导入项目包" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await capture("zh-import");
    await page.keyboard.press("Escape");
  }
  const created = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/projects" &&
      response.request().method() === "POST",
  );
  await enter(page, projectName);
  const createdResponse = await created;
  expect(createdResponse.status()).toBe(201);
  const project =
    (await createdResponse.json()) as components["schemas"]["ProjectOutput"];
  await expect(page).toHaveURL(origin + "/p/" + project.id);
  await expect(
    page.getByRole("link", { name: "还没有模型密钥" }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "模型密钥", exact: true }),
  ).toHaveCount(0);
  await enter(page, page.getByRole("button", { name: "添加第一个节点" }));
  const newNode = page.getByRole("dialog");
  const title = "桥灯熄灭之前";
  await tabTo(page, newNode.getByLabel("标题"));
  await page.keyboard.insertText(title);
  await enter(
    page,
    newNode.getByRole("button", { name: "添加节点", exact: true }),
  );
  await expect(
    page.getByRole("treeitem", { name: new RegExp(title) }),
  ).toBeVisible();
  await capture("zh-first-node");
  expect(violations).toEqual([]);
});
