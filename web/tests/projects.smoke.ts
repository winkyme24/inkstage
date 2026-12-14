import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { join } from "node:path";
import { test } from "./support/smoke";
import { openSmokeSession } from "./support/smoke-session";

async function picture(page: Page, name: string) {
  const folder = process.env.INKSTAGE_PROJECT_SCREENSHOTS;
  if (folder)
    await page.screenshot({
      path: join(folder, name + ".png"),
      fullPage: true,
    });
}

test("uses the project and settings screens against the SQLite-backed server", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(120_000);
  const policyErrors: string[] = [];
  page.on("console", (message) => {
    if (/content security policy/iu.test(message.text()))
      policyErrors.push(message.text());
  });

  await page.setViewportSize({ width: 1366, height: 768 });
  await openSmokeSession(page);
  await page.request.put("/api/local/settings/locale", {
    data: { locale: "en" },
  });
  const prior = await page.request.get("/api/projects?limit=100");
  for (const project of await prior.json()) {
    await page.request.delete("/api/projects/" + project.id);
  }
  await page.goto("/projects");
  await expect(
    page.getByRole("heading", { name: "Project list" }),
  ).toBeVisible();
  expect(
    (
      await page.request.put("/api/local/settings/locale", {
        data: { locale: "zh-CN" },
      })
    ).ok(),
  ).toBe(true);
  await page.reload();
  await expect(page.getByRole("button", { name: "新建项目" })).toBeVisible();
  await picture(page, "zh-1366-empty");
  await page.getByRole("button", { name: "新建项目" }).click();
  await expect(page.getByRole("combobox", { name: "写作语言" })).toHaveValue(
    "zh-CN",
  );
  await picture(page, "zh-1366-create");
  expect(
    (
      await page.request.put("/api/local/settings/locale", {
        data: { locale: "en" },
      })
    ).ok(),
  ).toBe(true);
  await page.reload();
  await expect(page.getByRole("button", { name: "New project" })).toBeVisible();
  await picture(page, "en-1366-empty");
  await page.getByRole("button", { name: "New project" }).click();
  const create = page.getByRole("dialog", { name: "New project" });
  await expect(
    create.getByRole("combobox", { name: "Writing language" }),
  ).toHaveValue("en");
  await create.getByLabel("Project name").fill("Paper Observatory");
  await picture(page, "en-1366-create");
  await create.getByRole("button", { name: "New project" }).press("Enter");
  await expect(page).toHaveURL(/\/p\/[\w-]+$/u);
  await expect(
    page.getByRole("button", { name: /first node/iu }),
  ).toBeVisible();
  await page
    .getByRole("link", { name: "Projects", exact: true })
    .first()
    .click();
  await expect(
    page.getByRole("button", { name: "Paper Observatory", exact: true }),
  ).toBeVisible();

  await page.setViewportSize({ width: 1920, height: 1080 });
  await picture(page, "en-1920-projects");
  await page
    .getByRole("button", { name: "Rename Paper Observatory" })
    .press("Enter");
  const rename = page.getByRole("dialog", { name: "Rename project" });
  await rename.getByLabel("Project name").fill("Distant Lantern");
  await picture(page, "en-1920-rename");
  await rename.getByRole("button", { name: "Save" }).press("Enter");
  await expect(
    page.getByRole("button", { name: "Distant Lantern", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Delete Distant Lantern" }).click();
  const deletion = page.getByRole("dialog", { name: "Delete Distant Lantern" });
  await picture(page, "en-1920-delete");
  const download = page.waitForEvent("download");
  await deletion
    .getByRole("button", { name: "Export project file first" })
    .click();
  expect((await download).suggestedFilename()).toBe("inkstage-project.json");
  await expect(
    deletion.getByRole("button", { name: "Export project file first" }),
  ).toBeFocused();
  await deletion.getByRole("button", { name: "Delete project" }).press("Enter");
  await expect(
    page.getByRole("button", { name: "Recently deleted projects" }),
  ).toBeFocused();
  await page
    .getByRole("button", { name: "Recently deleted projects" })
    .press("Enter");
  await expect(
    page.getByRole("button", { name: "Restore Distant Lantern" }),
  ).toBeVisible();
  await picture(page, "en-1920-recently-deleted");
  await page
    .getByRole("button", { name: "Restore Distant Lantern" })
    .press("Enter");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Restore", exact: true })
    .press("Enter");
  await expect(
    page.getByRole("button", { name: "Distant Lantern", exact: true }),
  ).toBeVisible();

  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await picture(page, "en-1920-account");
  await page
    .getByRole("combobox", { name: "Interface language" })
    .selectOption("zh-CN");
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await page.getByRole("button", { name: "Save" }).press("Enter");
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await expect(page.getByRole("heading", { name: "设置" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("combobox", { name: "界面语言" })).toHaveValue(
    "zh-CN",
  );
  await picture(page, "zh-1920-account");

  await page.getByRole("link", { name: "项目", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Distant Lantern", exact: true }),
  ).toBeVisible();
  await picture(page, "zh-1920-projects");
  await page.setViewportSize({ width: 1366, height: 768 });
  await picture(page, "zh-1366-projects");
  await page.getByRole("button", { name: "导入项目包" }).press("Enter");
  const importing = page.getByRole("dialog", { name: "导入项目包" });
  await importing.getByLabel("项目包文件").setInputFiles({
    name: "rain-notes.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify({
        format: "inkstage.bundle",
        format_version: 1,
        project: { name: "雨声记录", writing_language: "zh-CN" },
        outline_nodes: [
          {
            id: "00000000-0000-4000-8000-000000000010",
            title: "窗边的雨",
            entity_ids: ["22222222-0000-4000-8000-000000000010"],
          },
        ],
      }),
    ),
  });
  await picture(page, "zh-1366-import");
  await importing.getByRole("button", { name: "导入为新项目" }).press("Enter");
  const result = page.getByRole("dialog", { name: "已导入《雨声记录》" });
  await expect(
    result.getByText("「窗边的雨」涉及的第 1 张卡片不存在。"),
  ).toBeVisible();
  await expect(result.getByText("卡片 · 0", { exact: true })).toBeVisible();
  await picture(page, "zh-1366-import-result");
  await result.getByRole("button", { name: "返回项目列表" }).press("Enter");
  await expect(
    page.getByRole("button", { name: "雨声记录", exact: true }),
  ).toBeVisible();

  const existing = await page.request.get("/api/projects");
  await expect(existing).toBeOK();
  const names = [
    "夏夜的候车室",
    "山路尽头",
    "一张旧船票",
    "桥头的早餐铺",
    "玻璃房里的风",
    "从北坡出发",
    "停摆的钟",
    "树影来信",
    "晨雾之后",
  ].slice(0, 11 - (await existing.json()).length);
  for (const name of names) {
    const seeded = await page.request.post("/api/projects", {
      headers: { Origin: baseURL ?? "" },
      data: { name, writing_language: "zh-CN" },
    });
    expect(seeded.status()).toBe(201);
  }
  await page.reload();
  const projects = page.getByRole("region", { name: "现有项目" });
  await expect(projects.getByRole("listitem")).toHaveCount(10);
  await expect(projects.getByRole("listitem").first()).toContainText(
    names.at(-1)!,
  );
  await expect(page.getByRole("button", { name: "上一页" })).toHaveCount(0);
  await picture(page, "zh-1366-projects-first-page");
  await page.getByRole("button", { name: "下一页" }).press("Enter");
  await expect(projects.getByRole("listitem")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "下一页" })).toHaveCount(0);
  await picture(page, "zh-1366-projects-last-page");

  await page.getByRole("link", { name: "设置", exact: true }).press("Enter");
  await picture(page, "zh-1366-account");
  await page.getByRole("link", { name: "启动密码" }).press("Enter");
  await expect(page.getByRole("heading", { name: "启动密码" })).toBeVisible();
  await picture(page, "zh-1366-password");
  async function changePassword(current: string | null, next: string | null) {
    if (current) await page.getByLabel("当前密码").fill(current);
    if (next) {
      await page.getByLabel("新密码", { exact: true }).fill(next);
      await page.getByLabel("再次输入新密码").fill(next);
    }
    const submit = page.getByRole("button", {
      name: next ? "保存" : "移除启动密码",
      exact: true,
    });
    await expect(submit).toBeEnabled();
    const response = page.waitForResponse(
      (result) => new URL(result.url()).pathname === "/api/local/password",
    );
    await submit.press("Enter");
    expect((await response).status()).toBe(200);
    await expect(page).not.toHaveURL(/\/password$/u);
  }
  const password = "invented-start-password";
  const changedPassword = "invented-changed-password";
  await changePassword(null, password);
  await page.goto("/password");
  await changePassword(password, changedPassword);
  await page.goto("/password");
  await page.getByRole("button", { name: "移除启动密码" }).click();
  await expect(page.getByRole("alert")).toContainText(
    "请输入当前密码，再移除启动密码。",
  );
  await expect(page.getByLabel("当前密码")).toBeFocused();
  await changePassword(changedPassword, null);
  await page.getByRole("link", { name: "设置", exact: true }).click();
  await page
    .getByRole("combobox", { name: "界面语言", exact: true })
    .selectOption("en");
  await page.getByRole("button", { name: "保存", exact: true }).press("Enter");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  expect(policyErrors).toEqual([]);
});
