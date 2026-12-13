import { expect, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const strings = {
  en: {
    actions: "Node actions",
    first: "Start a stretch here",
    last: "End the stretch here",
    nodeName: "Title",
    add: "Add node",
    move: "Move node",
    filter: "Filter",
    find: "Find text",
    remove: "Delete node",
    restore: "Put it back",
    trash: "Recently deleted",
    restoreEntry: "Restore subtree",
    restoreNamed: "Restore 东堤的空船",
    editCards: "Edit involved cards",
    save: "Save",
    unplaced: "Add unplaced node",
    place: "Place node",
    body: "Body",
  },
  "zh-CN": {
    actions: "节点操作",
    first: "从这里开始选段",
    last: "在这里结束选段",
    nodeName: "标题",
    add: "添加节点",
    move: "移动节点",
    filter: "筛选",
    find: "查找文字",
    remove: "删除节点",
    restore: "放回",
    trash: "最近删除",
    restoreEntry: "恢复子树",
    restoreNamed: "恢复「东堤的空船」",
    editCards: "编辑涉及卡片",
    save: "保存",
    unplaced: "添加未安放节点",
    place: "安放节点",
    body: "正文",
  },
};
const title = "东堤的空船";
const sibling = "敲响钟楼的人";

async function screenshot(page: Page, name: string) {
  const folder = process.env.INKSTAGE_OUTLINE_EDIT_SCREENSHOTS;
  if (!folder) return;
  await mkdir(folder, { recursive: true });
  await page.screenshot({ path: join(folder, name + ".png") });
}

for (const locale of ["en", "zh-CN"] as const) {
  test(`edits and restores the real outline in ${locale}`, async ({ page }) => {
    test.setTimeout(120_000);
    const labels = strings[locale];
    const email = process.env.INKSTAGE_SMOKE_EMAIL;
    const password = process.env.INKSTAGE_SMOKE_PASSWORD;
    await expect(
      await page.request.post("/api/auth/login", { data: { email, password } }),
    ).toBeOK();
    await expect(
      await page.request.patch("/api/me", { data: { locale } }),
    ).toBeOK();
    const setup = await page.request.post("/api/projects", {
      data: { name: "《冬潮来信》", writing_language: "zh-CN" },
    });
    await expect(setup).toBeOK();
    const project =
      (await setup.json()) as components["schemas"]["ProjectOutput"];
    const endpoint = `/api/projects/${project.id}/outline/nodes`;
    const create = async (
      data: Pick<
        components["schemas"]["OutlineCreate"],
        "title" | "body" | "purpose" | "parent_id"
      >,
    ) => {
      const response = await page.request.post(endpoint, { data });
      await expect(response).toBeOK();
      return (await response.json()) as components["schemas"]["NodeDetail"];
    };
    const part = await create({ title: "第一卷　河灯" });
    const first = await create({
      title,
      parent_id: part.id,
      body: "雾还没散，修表匠在东堤捡到一封潮湿的信。空船在石阶边晃动，船篷上挂着一截蓝布。她把信夹进账册，沿着堤岸去找守钟人。",
      purpose: "把迟到的来信与空船连在一起，让读者有理由怀疑夜里的渡口。",
    });
    const middle = await create({ title: "蓝布上的针脚", parent_id: part.id });
    const last = await create({ title: sibling, parent_id: part.id });
    await expect(
      await page.request.post(`/api/projects/${project.id}/entities`, {
        data: { name: "东堤旧码头", kind: "place" },
      }),
    ).toBeOK();
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.goto(`/p/${project.id}?node=${first.id}`);
    const row = (name: string) =>
      page.getByRole("treeitem", { name: new RegExp(name) });
    const menu = async (name: string) => {
      await page.getByRole("button", { name: labels.actions }).click();
      await page.getByRole("menuitem", { name, exact: true }).click();
    };
    const confirm = async (name: string) => {
      await page
        .getByRole("dialog")
        .getByRole("button", { name, exact: true })
        .press("Enter");
      await expect(page.getByRole("dialog")).toHaveCount(0);
    };
    await expect(row(title)).toBeVisible();
    await menu(labels.first);
    await row(sibling).click();
    await menu(labels.last);
    await expect(page).toHaveURL(
      new RegExp(`after=${first.id}.*before=${last.id}`),
    );
    await expect(row("蓝布上的针脚")).toHaveAttribute("data-range", "between");
    await screenshot(page, `${locale}-1366-stretch`);

    await row(title).press("Control+Shift+Enter");
    await page
      .getByRole("dialog")
      .getByLabel(labels.nodeName, { exact: true })
      .fill("石阶下的字条");
    await confirm(labels.add);
    await expect(row("石阶下的字条")).toBeFocused();

    await row(title).press("Alt+ArrowDown");
    await expect(page.getByRole("dialog", { name: labels.move })).toBeVisible();
    await screenshot(page, `${locale}-1366-move`);
    await confirm(labels.move);
    await expect(row(title)).toBeFocused();
    const moved = await page.request.get(`${endpoint}/${first.id}`);
    expect(
      ((await moved.json()) as components["schemas"]["NodeDetail"]).position,
    ).toBeGreaterThan(middle.position!);

    await page.getByRole("button", { name: labels.filter }).click();
    await page.getByRole("searchbox", { name: labels.find }).fill("账册");
    await expect(row(title)).toBeVisible();
    await expect(row(sibling)).toHaveCount(0);
    await screenshot(page, `${locale}-1366-filter`);
    await page.getByRole("searchbox", { name: labels.find }).clear();
    await page.getByRole("button", { name: labels.filter }).click();

    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.getByRole("button", { name: labels.editCards }).click();
    const picker = page.getByRole("dialog");
    await picker.getByRole("button", { name: /东堤旧码头/u }).click();
    const write = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === `${endpoint}/${first.id}` &&
        response.request().method() === "PATCH",
    );
    await picker
      .getByRole("button", { name: labels.save, exact: true })
      .click();
    expect((await write).ok()).toBe(true);
    await expect(page.getByText("东堤旧码头", { exact: true })).toBeVisible();
    await screenshot(page, `${locale}-1920-editor`);

    await menu(labels.remove);
    await expect(
      page.getByRole("dialog", { name: labels.remove }),
    ).toBeVisible();
    await screenshot(page, `${locale}-1920-delete`);
    await confirm(labels.remove);
    await expect(row(title)).toHaveCount(0);
    await page
      .getByRole("button", { name: labels.restore, exact: true })
      .press("Enter");
    await expect(row("石阶下的字条")).toBeVisible();
    await menu(labels.remove);
    await confirm(labels.remove);
    await page.getByRole("button", { name: labels.trash, exact: true }).click();
    await expect(
      page.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
    await screenshot(page, `${locale}-1920-trash`);
    await page.getByRole("button", { name: labels.restoreNamed }).click();
    await confirm(labels.restoreEntry);
    await expect(row(title)).toBeFocused();
    await expect(row("石阶下的字条")).toBeVisible();

    await page.getByRole("button", { name: labels.unplaced }).click();
    await page
      .getByRole("dialog")
      .getByLabel(labels.nodeName, { exact: true })
      .fill("背面未落款");
    await confirm(labels.add);
    await menu(labels.place);
    await confirm(labels.place);
    await expect(row("背面未落款")).toBeFocused();
    await expect(
      await page.request.patch("/api/me", { data: { locale: "en" } }),
    ).toBeOK();
  });
}
