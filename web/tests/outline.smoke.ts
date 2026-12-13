import { expect, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const screenshots = process.env.INKSTAGE_OUTLINE_SCREENSHOTS;
type Node = components["schemas"]["NodeDetail"];

const languages = {
  en: {
    project: "Sample lighthouse",
    title: "Sample arrival",
    empty: "Start your outline",
    addFirst: "Add the first node",
    add: "Add node",
    field: "Title",
    body: "Body",
    child: "Sample crossing",
    parked: "Sample fragment",
    unplaced: "Unplaced",
    conflict: "This version has changed",
    keep: "Keep my draft",
    change: "A sample draft from this window.",
    remote: "A sample revision from another window.",
    seedBody: "A small boat crosses the harbour just before sunrise.",
    seedPurpose: "Introduce the harbour and the ferryman.",
    card: "Sample harbour",
    moreCards: ["Lantern ticket", "Harbour bell"],
    gap: "An open question",
    state: "Node state",
    pin: "Pin",
    hideCover: "Hide cover",
    showCover: "Show cover",
  },
  "zh-CN": {
    project: "灯塔样例",
    title: "清晨抵达",
    empty: "开始写脉络",
    addFirst: "添加第一个节点",
    add: "添加节点",
    field: "标题",
    body: "正文",
    child: "穿过渡口",
    parked: "未定片段",
    unplaced: "未安放",
    conflict: "当前版本已变化",
    keep: "保留我的草稿",
    change: "这一段是当前窗口的草稿。",
    remote: "这一段由另一个窗口修改。",
    seedBody: "天刚亮，小船穿过港口。渡船上的人听见远处传来的钟声。",
    seedPurpose: "交代渡口的环境，并引出船夫。",
    card: "示例渡口",
    moreCards: ["渡船票", "港口钟"],
    gap: "留待补写的问题",
    state: "节点状态",
    pin: "钉选",
    hideCover: "隐藏封面",
    showCover: "显示封面",
  },
} as const;

async function shot(page: Page, file: string) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  if (!screenshots) return;
  await mkdir(screenshots, { recursive: true });
  await page.screenshot({ path: join(screenshots, file + ".png") });
}

test.afterEach(async ({ page }) => {
  const reset = await page.request.patch("/api/me", { data: { locale: "en" } });
  if (reset.status() !== 401) await expect(reset).toBeOK();
});

for (const [locale, strings] of Object.entries(languages)) {
  test(`edits the outline against SQLite in ${locale}`, async ({ page }) => {
    test.setTimeout(120_000);
    const email = process.env.INKSTAGE_SMOKE_EMAIL;
    const password = process.env.INKSTAGE_SMOKE_PASSWORD;
    const login = await page.request.post("/api/auth/login", {
      data: { email, password },
    });
    await expect(login).toBeOK();
    await expect(
      await page.request.patch("/api/me", { data: { locale } }),
    ).toBeOK();
    const created = await page.request.post("/api/projects", {
      data: { name: strings.project, writing_language: locale },
    });
    await expect(created).toBeOK();
    const project =
      (await created.json()) as components["schemas"]["ProjectOutput"];
    const endpoint = `/api/projects/${project.id}/outline/nodes`;
    const widths = [1366, 1920];
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.goto(`/p/${project.id}`);
    await expect(
      page.getByRole("heading", { name: strings.empty }),
    ).toBeVisible();
    for (const width of widths) {
      await page.setViewportSize({
        width,
        height: width === 1366 ? 768 : 1080,
      });
      await shot(page, `${locale}-${width}-empty`);
    }
    await page.getByRole("button", { name: strings.addFirst }).focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(strings.field, { exact: true }).fill(strings.title);
    await dialog
      .getByRole("button", { name: strings.add, exact: true })
      .click();
    await expect(dialog).toBeHidden();
    await expect(page.getByLabel(strings.field, { exact: true })).toHaveValue(
      strings.title,
    );
    const response = await page.request.get(endpoint);
    await expect(response).toBeOK();
    const tree =
      (await response.json()) as components["schemas"]["OutlineTree"];
    const rootNode = tree.tree[0];
    if (!rootNode)
      throw new Error(
        "The first node was missing after the create dialog closed.",
      );
    const entityIds: string[] = [];
    for (const name of [strings.card, ...strings.moreCards]) {
      const cardResponse = await page.request.post(
        `/api/projects/${project.id}/entities`,
        {
          data: { kind: "place", name },
        },
      );
      await expect(cardResponse).toBeOK();
      const card =
        (await cardResponse.json()) as components["schemas"]["EntityOutput"];
      entityIds.push(card.id);
    }
    const seed = await page.request.patch(`${endpoint}/${rootNode.id}`, {
      data: {
        revision: rootNode.revision,
        body: strings.seedBody,
        purpose: strings.seedPurpose,
        entity_ids: entityIds,
      },
    });
    await expect(seed).toBeOK();
    const node = (await seed.json()) as Node;
    const childResponse = await page.request.post(endpoint, {
      data: {
        title: strings.child,
        parent_id: node.id,
        pinned: true,
        state: "fixed",
      },
    });
    await expect(childResponse).toBeOK();
    const child = (await childResponse.json()) as Node;
    await expect(
      await page.request.patch(`${endpoint}/${child.id}`, {
        data: {
          revision: child.revision,
          body: strings.seedBody.repeat(4),
          purpose: strings.seedPurpose,
          entity_ids: entityIds,
        },
      }),
    ).toBeOK();
    await expect(
      await page.request.post(endpoint, {
        data: { title: strings.gap, parent_id: child.id, state: "open" },
      }),
    ).toBeOK();
    await expect(
      await page.request.post(endpoint, {
        data: { title: strings.parked, unplaced: true },
      }),
    ).toBeOK();
    await page.reload();
    const initial = page.getByRole("treeitem", {
      name: new RegExp(strings.title),
    });
    await expect(
      page.getByLabel(strings.field, { exact: true }),
    ).not.toBeFocused();
    await initial.focus();
    await page.keyboard.press("ArrowRight");
    const childRow = page.getByRole("treeitem", {
      name: new RegExp(strings.child),
    });
    await expect(childRow).toBeFocused();
    await page.keyboard.press("ArrowLeft");
    await expect(childRow).toHaveAttribute("aria-expanded", "false");
    await page.keyboard.press("ArrowLeft");
    await expect(initial).toBeFocused();
    await page.keyboard.press("F2");
    await expect(page.getByLabel(strings.field, { exact: true })).toBeFocused();
    await expect(
      page.getByRole("tree", { name: strings.unplaced }),
    ).toBeVisible();
    await expect(page.getByText(strings.card, { exact: true })).toBeVisible();
    await childRow.click();
    await childRow.press("ArrowRight");
    await expect(childRow).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByLabel(strings.field, { exact: true })).toHaveValue(
      strings.child,
    );
    await expect(
      page.getByRole("main").getByText(strings.title, { exact: true }),
    ).toHaveCount(2);
    await expect(
      page.getByRole("combobox", { name: strings.state }),
    ).toHaveValue("fixed");
    await expect(
      page.getByRole("button", { name: strings.pin, exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      page.getByRole("treeitem", { name: new RegExp(strings.gap) }),
    ).toHaveAttribute("aria-level", "3");
    for (const name of strings.moreCards)
      await expect(page.getByText(name, { exact: true })).toBeVisible();
    await expect(page.getByLabel(strings.body, { exact: true })).toHaveCSS(
      "background-image",
      /repeating-linear-gradient/u,
    );
    for (const width of widths) {
      await page.setViewportSize({
        width,
        height: width === 1366 ? 768 : 1080,
      });
      await shot(page, `${locale}-${width}-loaded`);
    }
    await page.getByRole("button", { name: strings.hideCover }).click();
    await expect(page.getByRole("complementary").locator("img")).toHaveCount(0);
    await page.getByRole("button", { name: strings.showCover }).click();
    await initial.click();
    await expect(page.getByLabel(strings.field, { exact: true })).toHaveValue(
      strings.title,
    );

    const body = page.getByLabel(strings.body, { exact: true });
    await body.dispatchEvent("compositionstart");
    await body.fill(strings.change);
    if (locale === "en") {
      const firstTab = await page.evaluate(() =>
        sessionStorage.getItem("inkstage:draft-tab"),
      );
      const opened = page.waitForEvent("popup");
      await page.evaluate(() => {
        window.open(window.location.href);
      });
      const duplicate = await opened;
      const otherBody = duplicate.getByLabel(strings.body, { exact: true });
      await expect(otherBody).toHaveValue(strings.seedBody);
      const secondTab = await duplicate.evaluate(() =>
        sessionStorage.getItem("inkstage:draft-tab"),
      );
      expect(secondTab).toBeTruthy();
      expect(secondTab).not.toBe(firstTab);
      await otherBody.dispatchEvent("compositionstart");
      await otherBody.fill("Sample draft in the duplicated tab.");
      await duplicate.close();
      await expect(body).toHaveValue(strings.change);
    }
    await page.reload();
    await expect(body).toHaveValue(strings.change);

    const remote = await page.request.patch(`${endpoint}/${node.id}`, {
      data: { revision: node.revision, body: strings.remote, state: "fixed" },
    });
    await expect(remote).toBeOK();
    await body.press("Control+s");
    const conflict = page.getByRole("dialog", { name: strings.conflict });
    await expect(conflict).toBeVisible();
    await expect(conflict.getByText(strings.change)).toBeVisible();
    await expect(conflict.getByText(strings.remote)).toBeVisible();
    for (const width of widths) {
      await page.setViewportSize({
        width,
        height: width === 1366 ? 768 : 1080,
      });
      await shot(page, `${locale}-${width}-conflict`);
    }
    if (locale === "en") {
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: "Sign out", exact: true }).click();
      await page
        .getByRole("button", { name: "Keep drafts and sign out" })
        .click();
      await expect(
        page.getByRole("heading", { name: "Sign in" }),
      ).toBeVisible();
      await expect(
        await page.request.post("/api/auth/login", {
          data: { email, password },
        }),
      ).toBeOK();
      await page.goto(`/p/${project.id}?node=${node.id}`);
      await expect(body).toHaveValue(strings.change);
      await body.press("Control+s");
      await expect(conflict).toBeVisible();
    }
    await conflict.getByRole("button", { name: strings.keep }).click();
    await expect(conflict).toBeHidden();
    const saved = (await (
      await page.request.get(`${endpoint}/${node.id}`)
    ).json()) as Node;
    expect(saved.body).toBe(strings.change);
    expect(saved.state).toBe("fixed");
  });
}
