import { openSmokeSession, trackSmokeSession } from "./support/smoke-session";
import { expect, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const screenshots = process.env.INKSTAGE_OUTLINE_SCREENSHOTS;
type Node = components["schemas"]["NodeDetail"];

const languages = {
  en: {
    stateField: "State",
    project: "Sample lighthouse",
    title: "Sample arrival",
    addFirst: "Add the first node",
    add: "Add node",
    field: "Title",
    body: "Body",
    child: "Sample crossing",
    parked: "Sample fragment",
    unplaced: "Unplaced",
    conflict: /Two versions of/,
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
    stateField: "状态",
    project: "回水镇的夜信",
    title: "第一部 · 封航令",
    addFirst: "添加第一个节点",
    add: "添加节点",
    field: "标题",
    body: "内容",
    child: "黎明前的渡船",
    parked: "值更人吞掉的半句话",
    unplaced: "未安放",
    conflict: /有两份修改/,
    keep: "保留我的草稿",
    change: "这一段是当前窗口的草稿。",
    remote: "这一段由另一个窗口修改。",
    seedBody: "县里的封航令今早送到，北岸却还有一封急信等着摆渡。",
    seedPurpose: "让小满先认出票背的水线，再决定要不要把信交给水闸值守。",
    card: "回水渡口",
    moreCards: ["磨边船票", "北岸夜航旧例"],
    gap: "谁在票背画下了水线？",
    state: "节点状态",
    pin: "钉选",
    hideCover: "隐藏封面",
    showCover: "显示封面",
  },
} as const;

const chinesePreview = {
  body: [
    "天还没亮，回水渡口就挂出了封航的白旗。小满从石阶下解开一只空船，发现船座底下压着一封没写收信人的信。",
    "船夫递给她一张磨边的旧船票。票背有三道墨线，恰好和北岸水尺上被刮掉的三格相合。她把船票收了起来，只问了今天第一班船几点开。",
    "上游传来一声短钟。岸上的人还在等放行的告示，小满已经把信塞进油布袋，踩着湿滑的石阶往北岸走。",
  ].join("\n\n"),
  parts: [
    { title: "第二部 · 疏洪图", child: "拆开浸湿的信封" },
    { title: "第三部 · 开闸之前", child: "把灯移到北岸" },
  ],
  parked: "旧闸门的铃声",
  sibling: "封条上的印泥",
  clue: "比对船票和潮时簿",
};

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
  const reset = await page.request.put("/api/local/settings/locale", {
    data: { locale: "en" },
  });
  if (reset.status() !== 401) await expect(reset).toBeOK();
});

test("keeps the longer source after its saved copy, reload, and close", async ({
  page,
  baseURL,
}) => {
  test.setTimeout(120_000);
  const login = await openSmokeSession(page);
  await expect(login).toBeOK();
  await expect(
    await page.request.put("/api/local/settings/locale", {
      data: { locale: "en" },
    }),
  ).toBeOK();
  const projectResponse = await page.request.post("/api/projects", {
    data: {
      name: "Draft recovery sample",
      writing_language: "en",
    },
  });
  await expect(projectResponse).toBeOK();
  const project =
    (await projectResponse.json()) as components["schemas"]["ProjectOutput"];
  const source = await page.context().newPage();
  try {
    const endpoint = `/api/projects/${project.id}/outline/nodes`;
    const created = await page.request.post(endpoint, {
      data: { title: "Sample passage" },
    });
    await expect(created).toBeOK();
    const node = (await created.json()) as Node;
    const nodeEndpoint = `${endpoint}/${node.id}`;
    const location = new URL(`/p/${project.id}?node=${node.id}`, baseURL).href;
    const shorter = "The first paragraph stays.";
    const longer = `${shorter}\n\nThe second paragraph stays too.`;

    await source.route(`**${nodeEndpoint}`, async (route) => {
      if (route.request().method() === "PATCH") {
        await route.fulfill({
          status: 422,
          json: {
            error: {
              code: "validation_failed",
              message: "Sample save was refused",
              params: {},
            },
          },
        });
      } else await route.continue();
    });
    await source.goto(location);
    const sourceBody = source.getByRole("textbox", {
      name: "Body",
      exact: true,
    });
    await sourceBody.fill(longer);
    await sourceBody.press("Control+s");
    await expect(
      source.getByText("Sample save was refused", { exact: false }),
    ).toBeVisible();

    await page.goto(location);
    const offer = page.getByRole("button", { name: "Open draft", exact: true });
    await offer.click();
    const copy = page.getByRole("textbox", { name: "Body", exact: true });
    await expect(copy).toHaveValue(longer);
    await copy.fill(shorter);
    await copy.press("Control+s");
    await expect
      .poll(
        async () =>
          ((await (await page.request.get(nodeEndpoint)).json()) as Node).body,
      )
      .toBe(shorter);

    await source.reload();
    await expect(sourceBody).toHaveValue(longer);
    await source.close();
    await page.reload();
    await expect(
      page.getByText("A closed window left unsaved text."),
    ).toBeVisible({ timeout: 15_000 });
    await offer.click();
    await expect(copy).toHaveValue(longer);
    await page
      .getByRole("button", { name: "Discard draft", exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Discard draft" })
      .click();
    const saved = (await (await page.request.get(nodeEndpoint)).json()) as Node;
    await expect(
      await page.request.patch(nodeEndpoint, {
        data: { body: longer, revision: saved.revision },
      }),
    ).toBeOK();
    await page.reload();
    await expect(copy).toHaveValue(longer);
    await expect(offer).toHaveCount(0);
  } finally {
    if (!source.isClosed()) await source.close();
    await expect(
      await page.request.delete(`/api/projects/${project.id}`),
    ).toBeOK();
  }
});

for (const [locale, strings] of Object.entries(languages)) {
  test(`edits the outline against SQLite in ${locale}`, async ({ page }) => {
    test.setTimeout(120_000);
    const login = await openSmokeSession(page);
    await expect(login).toBeOK();
    await expect(
      await page.request.put("/api/local/settings/locale", {
        data: { locale },
      }),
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
      page.getByRole("heading", { name: project.name, level: 1 }),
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
    const cardKinds = ["place", "item", "lore"] as const;
    for (const [index, name] of [
      strings.card,
      ...strings.moreCards,
    ].entries()) {
      const cardResponse = await page.request.post(
        `/api/projects/${project.id}/entities`,
        {
          data: {
            kind: cardKinds[index],
            name,
            provenance: cardKinds[index] === "lore" ? "invented" : undefined,
          },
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
          body: locale === "zh-CN" ? chinesePreview.body : strings.seedBody,
          purpose: strings.seedPurpose,
          entity_ids: entityIds,
        },
      }),
    ).toBeOK();
    const gapResponse = await page.request.post(endpoint, {
      data: { title: strings.gap, parent_id: child.id, state: "open" },
    });
    await expect(gapResponse).toBeOK();
    await expect(
      await page.request.post(endpoint, {
        data: { title: strings.parked, unplaced: true },
      }),
    ).toBeOK();
    if (locale === "zh-CN") {
      const gap = (await gapResponse.json()) as Node;
      await expect(
        await page.request.post(endpoint, {
          data: { title: chinesePreview.sibling, parent_id: node.id },
        }),
      ).toBeOK();
      await expect(
        await page.request.post(endpoint, {
          data: { title: chinesePreview.clue, parent_id: gap.id },
        }),
      ).toBeOK();
      for (const part of chinesePreview.parts) {
        const response = await page.request.post(endpoint, {
          data: { title: part.title },
        });
        await expect(response).toBeOK();
        const parent = (await response.json()) as Node;
        await expect(
          await page.request.post(endpoint, {
            data: { title: part.child, parent_id: parent.id },
          }),
        ).toBeOK();
      }
      await expect(
        await page.request.post(endpoint, {
          data: { title: chinesePreview.parked, unplaced: true },
        }),
      ).toBeOK();
    }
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
    const cardTitle = page.getByText(strings.card, { exact: true });
    const cardRow = page.locator("li").filter({ has: cardTitle });
    const [stamp, cardName] = await Promise.all([
      cardRow.locator("span[aria-hidden=true]").boundingBox(),
      cardTitle.boundingBox(),
    ]);
    expect(cardName?.x).toBeGreaterThan(stamp?.x ?? 0);
    expect(cardName?.y).toBeLessThan((stamp?.y ?? 0) + (stamp?.height ?? 0));
    if (locale === "zh-CN") {
      for (const [title, indent] of [
        [strings.child, 34],
        [chinesePreview.sibling, 34],
        [strings.gap, 51],
        [chinesePreview.clue, 68],
      ] as const) {
        const text = page.getByRole("tree").getByText(title, { exact: true });
        const offset = await text.evaluate(
          (element) =>
            element.getBoundingClientRect().left -
            (element.closest('[role="treeitem"]')?.getBoundingClientRect()
              .left ?? 0),
        );
        expect(offset).toBeCloseTo(indent, 0);
      }
      const gapTitle = page
        .getByRole("tree")
        .getByText(strings.gap, { exact: true });
      await gapTitle.hover();
      await expect(gapTitle).toHaveCSS("color", "rgb(152, 63, 34)");
      await expect(gapTitle).toHaveCSS("font-weight", "700");
      await expect(
        gapTitle.locator('xpath=ancestor::*[@role="treeitem"]'),
      ).toHaveCSS("background-color", "rgb(251, 235, 218)");
      await page.mouse.move(0, 0);
      const [title, star] = await Promise.all([
        childRow.getByText(strings.child, { exact: true }).boundingBox(),
        childRow.getByRole("img").boundingBox(),
      ]);
      expect(
        (star?.x ?? 0) - ((title?.x ?? 0) + (title?.width ?? 0)),
      ).toBeCloseTo(7, 0);
      for (const part of chinesePreview.parts) {
        await expect(
          page.getByRole("treeitem", { name: new RegExp(part.title) }),
        ).toBeVisible();
      }
      await expect(
        page.getByRole("treeitem", { name: new RegExp(chinesePreview.parked) }),
      ).toBeVisible();
      await expect(page.getByLabel(strings.body, { exact: true })).toHaveValue(
        chinesePreview.body,
      );
    }
    await expect(page.getByLabel(strings.body, { exact: true })).toHaveCSS(
      "background-image",
      /repeating-linear-gradient/u,
    );
    await page.getByRole("main").focus();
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
    await expect(
      conflict.getByText(strings.stateField, { exact: true }),
    ).toHaveCount(0);
    for (const width of widths) {
      await page.setViewportSize({
        width,
        height: width === 1366 ? 768 : 1080,
      });
      await shot(page, `${locale}-${width}-conflict`);
    }
    if (locale === "en") {
      await page.keyboard.press("Escape");
      const password = "invented-outline-password";
      await expect(
        await page.request.put("/api/local/password", {
          data: { new_password: password },
        }),
      ).toBeOK();
      await page.reload();
      await page
        .getByRole("button", { name: "Lock Inkstage", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Keep drafts and lock Inkstage" })
        .click();
      await expect(
        page.getByRole("heading", { name: "Open Inkstage", exact: true }),
      ).toBeVisible();
      await page.getByLabel("Start password").fill(password);
      await page
        .getByRole("button", { name: "Open Inkstage", exact: true })
        .click();
      await expect(body).toHaveValue(strings.change);
      await expect(await trackSmokeSession(page)).toBeOK();
      await expect(
        await page.request.put("/api/local/password", {
          data: { current_password: password, new_password: null },
        }),
      ).toBeOK();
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
    if (locale === "en") {
      await expect(
        page.getByText("A closed window left unsaved text."),
      ).toBeVisible();
      await page.getByRole("button", { name: "Discard", exact: true }).click();
      const discard = page.getByRole("dialog", { name: "Discard this draft?" });
      await discard
        .getByRole("button", { name: "Cancel", exact: true })
        .click();
      await page
        .getByRole("button", { name: "Open draft", exact: true })
        .click();
      await expect(body).toHaveValue("Sample draft in the duplicated tab.");
      await body.press("Control+s");
      await conflict.getByRole("button", { name: strings.keep }).click();
      await expect(conflict).toBeHidden();
      await expect
        .poll(async () =>
          page.evaluate(() =>
            Object.values(localStorage).some((text) =>
              text.includes("Sample draft in the duplicated tab."),
            ),
          ),
        )
        .toBe(false);
      await page.reload();
      await expect(body).toHaveValue("Sample draft in the duplicated tab.");
      await expect(
        page.getByRole("button", { name: "Open draft", exact: true }),
      ).toHaveCount(0);
    }
  });
}
