import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const labels = {
  en: {
    nav: "Writing",
    add: "+ New scene",
    name: "Scene title",
    create: "Create and plan",
    position: "Position",
    notes: "Notes for this scene",
    more: "More about this scene",
    reveal: "What this scene reveals",
    rename: "Rename scene",
    save: "Save",
    reorder: "Reorder",
    up: "Move “铜锁背面” up",
    done: "Done",
    settings: "Writing settings",
    addSample: "+ Add style sample",
    sampleName: "Sample name",
    text: "Sample text",
    saveSettings: "Save settings",
  },
  "zh-CN": {
    nav: "正文",
    add: "+ 新建",
    name: "场名",
    create: "创建并备场",
    position: "位置",
    notes: "这一场的备注",
    more: "这一场的更多信息",
    reveal: "这一场揭开了什么",
    rename: "改场名",
    save: "保存",
    reorder: "调整顺序",
    up: "上移「铜锁背面」",
    done: "完成",
    settings: "写作设置",
    addSample: "+ 添加文字样本",
    sampleName: "样本名称",
    text: "样本",
    saveSettings: "保存设置",
  },
} as const;

async function screenshot(page: Page, name: string) {
  const folder = process.env.INKSTAGE_SCENES_SCREENSHOTS;
  if (!folder) return;
  await mkdir(folder, { recursive: true });
  await page.screenshot({ path: join(folder, name + ".png") });
}

test.afterEach(async ({ page }) => {
  await page.request.patch("/api/me", { data: { locale: "en" } });
});

for (const locale of ["en", "zh-CN"] as const) {
  test(`plans scenes and saves writing settings in ${locale}`, async ({
    page,
  }) => {
    test.setTimeout(120_000);
    const words = labels[locale];
    await page.setViewportSize({ width: 1366, height: 768 });
    const email = process.env.INKSTAGE_SMOKE_EMAIL;
    const password = process.env.INKSTAGE_SMOKE_PASSWORD;
    await expect(
      await page.request.post("/api/auth/login", { data: { email, password } }),
    ).toBeOK();
    await expect(
      await page.request.patch("/api/me", { data: { locale } }),
    ).toBeOK();
    const created = await page.request.post("/api/projects", {
      data: { name: "潮汐钟", writing_language: "zh-CN" },
    });
    await expect(created).toBeOK();
    const project =
      (await created.json()) as components["schemas"]["ProjectOutput"];
    const projectApi = `/api/projects/${project.id}`;
    const anchor = await page.request.post(`${projectApi}/outline/nodes`, {
      data: { title: "守钟人找到了铜钥匙" },
    });
    await expect(anchor).toBeOK();
    const node = (await anchor.json()) as components["schemas"]["NodeDetail"];
    const person = await page.request.post(`${projectApi}/entities`, {
      data: {
        kind: "character",
        name: "阿芜",
        data: { true_self: { identity: "曾替守钟人送信。" } },
      },
    });
    await expect(person).toBeOK();
    const character =
      (await person.json()) as components["schemas"]["EntityOutput"];
    const first = await page.request.post(`${projectApi}/scenes`, {
      data: {
        title: "钟楼上的风",
        placement: { placed: true },
        cast: [{ character_id: character.id }],
        outline_node_ids: [node.id],
        brief: {
          notes: "阿芜踩着松动的石阶上楼。让读者先听到风，再听见潮汐钟。",
        },
      },
    });
    await expect(first).toBeOK();
    const planned =
      (await first.json()) as components["schemas"]["SceneDetail"];
    await page.goto(`/p/${project.id}`);
    await page.getByRole("link", { name: words.nav, exact: true }).click();
    await expect(
      page.getByRole("heading", { name: planned.title }),
    ).toBeVisible();
    await screenshot(page, `${locale}-01-plan`);
    await page.getByText(words.more, { exact: true }).click();
    await expect(page.getByRole("link", { name: node.title })).toHaveAttribute(
      "href",
      `/p/${project.id}?node=${node.id}`,
    );
    await page.getByLabel(words.reveal).fill("阿芜知道钥匙属于守钟人。");
    await page
      .getByLabel(words.notes)
      .fill("先写阿芜听到的风声，再写她认出铜钥匙。");
    const patch = page.waitForResponse(
      (response) =>
        response.request().method() === "PATCH" &&
        new URL(response.url()).pathname ===
          `${projectApi}/scenes/${planned.id}`,
    );
    await page.getByRole("button", { name: words.save, exact: true }).click();
    expect((await patch).ok()).toBe(true);
    await screenshot(page, `${locale}-02-details`);

    await page.getByRole("button", { name: words.add, exact: true }).click();
    const form = page.getByRole("dialog");
    const title = form.getByRole("textbox", { name: words.name });
    await expect(title).toBeFocused();
    await title.fill("钥匙留下的印子");
    await form.getByRole("combobox", { name: words.position }).selectOption("");
    await screenshot(page, `${locale}-03-create`);
    await title.press("Enter");
    await expect(
      page.getByRole("heading", { name: "钥匙留下的印子" }),
    ).toBeVisible();
    await page.getByRole("button", { name: words.rename }).click();
    const rename = page
      .getByRole("dialog")
      .getByRole("textbox", { name: words.name });
    await rename.fill("铜锁背面");
    await rename.press("Enter");
    await expect(page.getByRole("heading", { name: "铜锁背面" })).toBeVisible();

    await page.getByRole("button", { name: words.reorder }).click();
    await page.getByRole("button", { name: words.up }).click();
    await expect(page.getByRole("table").getByRole("row").nth(1)).toContainText(
      "铜锁背面",
    );
    await screenshot(page, `${locale}-04-order`);
    await page.getByRole("button", { name: words.done }).click();
    await expect(page.getByRole("heading", { name: "铜锁背面" })).toBeVisible();

    await page.getByRole("link", { name: words.settings }).click();
    await page.getByRole("button", { name: words.addSample }).click();
    await page
      .getByRole("textbox", { name: words.sampleName, exact: true })
      .fill("钟声");
    await page
      .getByRole("textbox", { name: words.text, exact: true })
      .fill("风从窗缝钻进来，吹响挂在门边的小铜铃。");
    const put = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `${projectApi}/writing`,
    );
    await page.getByRole("button", { name: words.saveSettings }).click();
    expect((await put).ok()).toBe(true);
    await page.reload();
    await expect(
      page.getByRole("textbox", { name: words.sampleName, exact: true }),
    ).toHaveValue("钟声");
    await screenshot(page, `${locale}-05-writing-settings`);
  });
}
