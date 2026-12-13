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
    addBefore: "Add before",
    addAfter: "Add after",
    move: "Move node",
    moved: "Node moved. Press Alt and the opposite arrow to undo.",
    moveUndone: "Node returned to its previous position.",
    filter: "Filter",
    find: "Find text",
    remove: "Delete node",
    restore: "Put it back",
    trash: "Recently deleted",
    restoreEntry: "Put back in outline",
    restoreNamed: "Restore 东堤的空船",
    editCards: "Edit involved cards",
    save: "Save",
    unplaced: "Add unplaced node",
    place: "Place node",
    takeOut: "Take out of outline",
    unplacedTree: "Unplaced",
    body: "Body",
  },
  "zh-CN": {
    actions: "节点操作",
    first: "从这里开始选段",
    last: "在这里结束选段",
    nodeName: "标题",
    add: "添加节点",
    addBefore: "在前面添加",
    addAfter: "在后面添加",
    move: "移动节点",
    moved: "已移动节点。按 Alt 加反方向键可撤销。",
    moveUndone: "节点已放回原位。",
    filter: "筛选",
    find: "查找文字",
    remove: "删除节点",
    restore: "放回",
    trash: "最近删除",
    restoreEntry: "放回脉络",
    restoreNamed: "恢复「东堤的空船」",
    editCards: "编辑涉及卡片",
    save: "保存",
    unplaced: "添加未安放节点",
    place: "安放节点",
    takeOut: "取出到未安放",
    unplacedTree: "未安放",
    body: "内容",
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
      > & { state?: components["schemas"]["State"] },
    ) => {
      const response = await page.request.post(endpoint, {
        data: { state: "rough", ...data },
      });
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
    const gap = "谁在退潮时解开缆绳";
    await create({ title: gap, parent_id: part.id, state: "open" });
    const last = await create({
      title: sibling,
      parent_id: part.id,
      body: "钟楼门没锁。修表匠刚走到楼梯口，楼上便响起两声钟。守钟人从窗边探出头，问她带来的信有没有署名。",
      purpose: "让守钟人认出来信，同时留下空船何时靠岸的问题。",
    });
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
    await page.getByRole("button", { name: labels.actions }).click();
    await expect(page.getByRole("menu")).toBeVisible();
    await screenshot(page, `${locale}-1366-node-menu`);
    await page
      .getByRole("menuitem", { name: labels.first, exact: true })
      .click();
    await row(sibling).click();
    await menu(labels.last);
    await expect(page).toHaveURL(
      new RegExp(`after=${first.id}.*before=${last.id}`),
    );
    await expect(row("蓝布上的针脚")).toHaveAttribute("data-range", "between");
    await expect(row("蓝布上的针脚")).toHaveCSS(
      "background-color",
      "rgb(248, 230, 207)",
    );
    await expect(row(gap)).toHaveAttribute("data-range", "between");
    await expect(row(gap)).toHaveCSS("background-color", "rgb(246, 212, 174)");
    await screenshot(page, `${locale}-1366-stretch`);

    await row(title).press("Control+Shift+Enter");
    const newTitle = page
      .getByRole("dialog")
      .getByLabel(labels.nodeName, { exact: true });
    await expect(newTitle).toBeFocused();
    await newTitle.fill("石阶下的字条");
    await newTitle.press("Enter");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(row("石阶下的字条")).toBeFocused();

    await row(title).click();
    await menu(labels.move);
    await expect(page.getByRole("dialog", { name: labels.move })).toBeVisible();
    await screenshot(page, `${locale}-1366-move`);
    await page.keyboard.press("Escape");
    const body = page.getByRole("textbox", { name: labels.body });
    const manuscript = (await body.inputValue()) + "她绕过堤边的灯。";
    await body.fill(manuscript);
    await row(title).press("Alt+ArrowDown");
    await expect(
      page.getByRole("status").filter({ hasText: labels.moved }),
    ).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(row(title)).toBeFocused();
    const moved = await page.request.get(`${endpoint}/${first.id}`);
    expect(
      ((await moved.json()) as components["schemas"]["NodeDetail"]).position,
    ).toBeGreaterThan(middle.position!);
    await expect(body).toHaveValue(manuscript);
    await row(title).press("Alt+ArrowUp");
    await expect(
      page.getByRole("status").filter({ hasText: labels.moveUndone }),
    ).toBeVisible();
    const undone = await page.request.get(`${endpoint}/${first.id}`);
    expect(
      ((await undone.json()) as components["schemas"]["NodeDetail"]).position,
    ).toBeLessThan(middle.position!);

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
    await screenshot(page, `${locale}-1920-card-picker`);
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

    const finalBody = manuscript + "她把木门轻轻带上。";
    await body.fill(finalBody);
    await menu(labels.remove);
    await expect(
      page.getByRole("dialog", { name: labels.remove }),
    ).toBeVisible();
    await screenshot(page, `${locale}-1920-delete`);
    await confirm(labels.remove);
    await expect(row(title)).toHaveCount(0);
    const putBack = page.getByRole("button", {
      name: labels.restore,
      exact: true,
    });
    let interrupted = false;
    await page.route(
      `**${endpoint}/${first.id}/restore`,
      async (route) => {
        interrupted = true;
        await route.abort("failed");
      },
      { times: 1 },
    );
    await putBack.press("Enter");
    await expect.poll(() => interrupted).toBe(true);
    await expect(putBack).toBeEnabled();
    await expect(putBack).toBeFocused();
    await putBack.press("Enter");
    await expect(row(title)).toBeFocused();
    await expect(body).toHaveValue(finalBody);
    await expect(row("石阶下的字条")).toBeVisible();
    await menu(labels.remove);
    await confirm(labels.remove);
    await page.getByRole("button", { name: labels.trash, exact: true }).click();
    await expect(
      page.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
    await screenshot(page, `${locale}-1920-trash`);
    await page.getByRole("button", { name: labels.restoreNamed }).click();
    const restoration = page.getByRole("dialog");
    await expect(
      restoration.getByRole("heading", { name: /东堤的空船/u }),
    ).toBeVisible();
    await expect(
      restoration.getByText("石阶下的字条", { exact: true }),
    ).toBeVisible();
    await screenshot(page, `${locale}-1920-restore-confirmation`);
    await confirm(labels.restoreEntry);
    await expect(row(title)).toBeFocused();
    await expect(body).toHaveValue(finalBody);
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
    await menu(labels.takeOut);
    await confirm(labels.takeOut);
    await expect(
      page
        .getByRole("tree", { name: labels.unplacedTree, exact: true })
        .getByRole("treeitem", { name: /背面未落款/u }),
    ).toBeFocused();

    for (const [action, name] of [
      [labels.addBefore, "退潮前的灯"],
      [labels.addAfter, "空船的来路"],
    ] as const) {
      await row(title).click();
      await menu(action);
      await page
        .getByRole("dialog")
        .getByLabel(labels.nodeName, { exact: true })
        .fill(name);
      await confirm(labels.add);
      await expect(row(name)).toBeFocused();
    }
    const displayed = await page.getByRole("treeitem").allTextContents();
    const original = displayed.findIndex((text) => text.includes(title));
    expect(displayed[original - 1]).toContain("退潮前的灯");
    // The existing child is visible between its parent and the next sibling.
    expect(displayed[original + 2]).toContain("空船的来路");
    await expect(
      await page.request.patch("/api/me", { data: { locale: "en" } }),
    ).toBeOK();
  });
}
