import { openSmokeSession } from "./support/smoke-session";
import { expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

test.afterEach(async ({ page }) => {
  if ((await page.request.get("/api/current-user")).ok())
    expect(
      await page.request.put("/api/local/settings/locale", {
        data: { locale: "en" },
      }),
    ).toBeOK();
});

for (const sample of [
  {
    locale: "en",
    viewport: { width: 1920, height: 1080 },
    title: "Model keys",
    add: "Add a model key",
    empty: "No model keys yet",
    edit: "Edit Sample key",
    replace: "Replace key",
    remove: "Delete Sample key",
    save: "Save only",
    test: "Save and test",
    result: "Passed · $0.0002",
    enabled: "Enabled",
    disabled: "Disabled",
    revoked: "Model key deleted.",
    replaceNamed: "Replace key for Repair sample",
    results: "Model test results",
    done: "Done",
  },
  {
    locale: "zh-CN",
    viewport: { width: 1366, height: 768 },
    title: "模型密钥",
    add: "添加模型密钥",
    empty: "还没有模型密钥",
    edit: "编辑「Sample key」",
    replace: "更换密钥",
    remove: "删除「Sample key」",
    save: "只保存",
    test: "保存并测试",
    result: "通过 · $0.0002",
    enabled: "启用",
    disabled: "已停用",
    revoked: "已删除模型密钥。",
    replaceNamed: "更换「样例·待读取」的密钥",
    results: "模型测试结果",
    done: "完成",
  },
] as const) {
  test(`uses model keys in ${sample.locale} with the SQLite-backed server`, async ({
    page,
    baseURL,
  }) => {
    await page.setViewportSize(sample.viewport);
    const screenshotDir = process.env.INKSTAGE_KEYS_SCREENSHOTS;
    if (screenshotDir) await mkdir(screenshotDir, { recursive: true });
    async function capture(state: string) {
      if (screenshotDir) {
        await page.screenshot({
          path: join(screenshotDir, `${sample.locale}-${state}.png`),
        });
      }
    }
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.name));
    page.on("console", (message) => {
      if (
        /content security policy|securitypolicyviolation/iu.test(message.text())
      ) {
        pageErrors.push("CSP");
      }
    });
    await page.route("**/*", async (route) => {
      const address = new URL(route.request().url());
      if (
        address.origin !== baseURL ||
        address.pathname === "/api/playground/generate"
      ) {
        pageErrors.push("Unexpected request");
        await route.abort();
      } else {
        await route.continue();
      }
    });
    expect(await openSmokeSession(page)).toBeOK();
    expect(
      await page.request.put("/api/local/settings/locale", {
        data: { locale: sample.locale },
      }),
    ).toBeOK();
    const previous = await page.request.get("/api/me/credentials?limit=100");
    await expect(previous).toBeOK();
    for (const key of await previous.json()) {
      await expect(
        await page.request.delete(`/api/me/credentials/${key.id}`),
      ).toBeOK();
    }
    await page.goto("/me/keys");
    await expect(
      page.getByRole("heading", { name: sample.title, level: 1, exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: sample.empty }),
    ).toBeVisible();
    await capture("empty");

    const add = page.getByRole("button", { name: sample.add });
    if (sample.locale === "en") await add.click();
    else {
      await add.focus();
      await page.keyboard.press("Enter");
    }
    let dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(
      dialog.locator("select").first().locator("option").nth(1),
    ).toBeAttached();
    await dialog.locator("select").first().selectOption("manual");
    await dialog
      .locator('select[name="provider"]')
      .selectOption("openai_compatible");
    await dialog
      .locator('input[name="base_url"]')
      .fill("https://models.example.test/v1");
    await capture("add");
    const maskedInput = dialog.locator('input[name="key"]');
    await expect(maskedInput).toHaveAttribute("type", "text");
    await expect(maskedInput).toHaveAttribute("autocomplete", "off");
    await expect(maskedInput).toHaveCSS("-webkit-text-security", "disc");
    await maskedInput.fill("invented-discard-smoke");
    const discardPrompt = page.waitForEvent("dialog");
    await page.evaluate(() => history.back());
    await (await discardPrompt).dismiss();
    await expect
      .poll(() => page.evaluate(() => location.search))
      .toBe("?action=add");
    await expect(page).toHaveURL(/action=add/u);
    await expect(maskedInput).toHaveValue("invented-discard-smoke");
    const acceptPrompt = page.waitForEvent("dialog");
    await page.evaluate(() => history.back());
    await (await acceptPrompt).accept();
    await expect(page).toHaveURL(/\/me\/keys$/u);
    await expect(add).toBeFocused();

    expect(
      await page.request.post("/api/me/credentials", {
        data: {
          label: "Sample key",
          provider: "openai",
          key: "invented-browser-smoke-key",
          tier_models: {
            "text.fast": "sample-fast",
            "text.strong": "sample-strong",
          },
          monthly_cap_usd: "1.25",
        },
      }),
    ).toBeOK();
    await page.reload();
    const edit = page.getByRole("button", { name: sample.edit });
    await expect(edit).toBeVisible();
    await expect(page.getByRole("columnheader").first()).toHaveCSS(
      "padding-top",
      sample.viewport.width === 1366 ? "8px" : "17px",
    );
    await capture("list");
    if (screenshotDir) {
      const listPath = "**/api/me/credentials?*";
      await page.route(listPath, async (route) => {
        const response = await route.fetch();
        const rows =
          (await response.json()) as components["schemas"]["CredentialOutput"][];
        const original = rows[0];
        const examples = original
          ? [
              {
                ...original,
                id: "00000000-0000-4000-8000-000000000010",
                label:
                  sample.locale === "zh-CN" ? "样例·待读取" : "Repair sample",
                unreadable: true,
                cap_unreliable: true,
                provider: "openai_compatible",
                base_url: "https://models.example.test/v1",
                priced: { "text.fast": true, "text.strong": false },
              },
              {
                ...original,
                id: "00000000-0000-4000-8000-000000000011",
                label:
                  sample.locale === "zh-CN"
                    ? "样例·服务拒绝"
                    : "Rejected sample",
                status: "invalid",
                base_url: "https://rejected.example.test/v1",
                provider: "openai_compatible",
              },
              {
                ...original,
                id: "00000000-0000-4000-8000-000000000012",
                label:
                  sample.locale === "zh-CN" ? "样例·已暂存" : "Disabled sample",
                status: "disabled",
                base_url: "https://standby.example.test/v1",
                provider: "openai_compatible",
              },
            ]
          : [];
        await route.fulfill({ response, json: [...rows, ...examples] });
      });
      await page.reload();
      await page.getByRole("button", { name: sample.replaceNamed }).waitFor();
      await capture("needs-attention");
      await page.getByRole("button", { name: sample.replaceNamed }).click();
      await expect(dialog.locator('input[name="key"]')).toBeFocused();
      await expect(
        dialog.locator('input[value="https://models.example.test/v1"]'),
      ).toBeVisible();
      await capture("unreadable-replacement");
      await page.keyboard.press("Escape");
      await page.unroute(listPath);
      await page.reload();
    }
    await edit.click();
    dialog = page.getByRole("dialog");
    await expect(dialog.locator('input[value="…-key"]')).toBeVisible();
    await capture("edit");
    {
      const modelTest = "**/api/playground/generate";
      await page.route(modelTest, async (route) => {
        const { model } = route.request().postDataJSON() as { model: string };
        if (model === "sample-fast") {
          await route.fulfill({
            status: 422,
            json: {
              error: {
                code: "ai.invalid_request",
                message: "Sample response",
                params: {},
              },
            },
          });
        } else {
          await route.fulfill({ json: { cost_usd: "0.0002" } });
        }
      });
      await dialog.getByRole("button", { name: sample.test }).click();
      const result = dialog.getByText(sample.result);
      await expect(result).toBeVisible();
      await expect(
        dialog.getByRole("region", { name: sample.results }),
      ).toBeFocused();
      await expect(result).toBeInViewport();
      await expect(
        dialog.getByRole("button", { name: sample.done }),
      ).toBeInViewport();
      await capture("test-results");
      await page.unroute(modelTest);
    }
    await dialog.getByRole("button", { name: sample.replace }).press("Enter");
    await expect(dialog.locator('input[name="key"]')).toBeFocused();
    await expect(dialog.locator('input[name="key"]')).toHaveValue("");
    await capture("replace");
    await page.keyboard.press("Escape");
    await expect(edit).toBeFocused();

    await edit.press("Enter");
    dialog = page.getByRole("dialog");
    await dialog.getByRole("checkbox", { name: sample.enabled }).press("Space");
    await dialog.getByRole("button", { name: sample.save }).press("Enter");
    await expect(
      page.getByText(sample.disabled, { exact: true }),
    ).toBeVisible();
    await capture("disabled");

    await edit.press("Enter");
    dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: sample.replace }).press("Enter");
    await dialog.locator('input[name="key"]').fill("invented-new-sample");
    await dialog.getByRole("button", { name: sample.save }).press("Enter");
    await expect(page.getByText("…mple")).toBeVisible();

    await page.getByRole("button", { name: sample.remove }).click();
    dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await capture("revoke");
    await dialog.getByRole("button", { name: sample.remove }).press("Enter");
    await expect(page.getByText(sample.revoked)).toBeVisible();
    await expect(
      page.getByRole("heading", { name: sample.empty }),
    ).toBeVisible();
    expect(pageErrors).toEqual([]);
  });
}
