import { randomUUID } from "node:crypto";
import { mkdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { expect } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";
import type { components } from "../src/api/schema";
import en from "../src/locales/en/transfer.json" with { type: "json" };
import zh from "../src/locales/zh-CN/transfer.json" with { type: "json" };
import { test } from "./support/smoke";

const screenshotDirectory = process.env.INKSTAGE_TRANSFER_SCREENSHOTS;

async function signIn(page: Page, locale: "en" | "zh-CN") {
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account was not configured.");
  expect(
    await page.request.post("/api/auth/login", {
      data: { email, password },
    }),
  ).toBeOK();
  expect(await page.request.patch("/api/me", { data: { locale } })).toBeOK();
}

async function snapshot(page: Page, filename: string) {
  if (!screenshotDirectory) return;
  await mkdir(screenshotDirectory, { recursive: true });
  await page.screenshot({
    path: join(screenshotDirectory, filename + ".png"),
    fullPage: true,
  });
}

const layouts = [
  { locale: "en", width: 1366, height: 768, messages: en, byKeyboard: false },
  { locale: "en", width: 1920, height: 1080, messages: en, byKeyboard: true },
  { locale: "zh-CN", width: 1366, height: 768, messages: zh, byKeyboard: true },
  {
    locale: "zh-CN",
    width: 1920,
    height: 1080,
    messages: zh,
    byKeyboard: false,
  },
] as const;

for (const { locale, width, height, messages, byKeyboard } of layouts) {
  test(`transfers an invented project in ${locale} at ${width}×${height}`, async ({
    page,
  }) => {
    const prefix = `${locale}-${width}x${height}`;
    const chinese = locale === "zh-CN";
    const name = chinese ? "雨后旧车站" : "The Station After the Rain";
    async function activate(control: Locator) {
      if (byKeyboard) await control.press("Enter");
      else await control.click();
    }

    await page.setViewportSize({ width, height });
    await signIn(page, locale);
    const created = await page.request.post("/api/projects", {
      data: {
        name,
        writing_language: locale,
      } satisfies components["schemas"]["ProjectCreate"],
    });
    expect(created.status()).toBe(201);
    const project =
      (await created.json()) as components["schemas"]["ProjectOutput"];
    const outlinePath = `/api/projects/${project.id}/outline/nodes`;
    const chapter = chinese ? "雨停" : "The Rain Stops";
    const beat = chinese ? "灯亮了" : "The Lantern Lights";
    const chosenCard = chinese ? "站台小屋" : "Platform Shelter";
    const omittedCard = chinese ? "旧车票" : "Old Ticket";
    const entityPath = `/api/projects/${project.id}/entities`;
    expect(
      (
        await page.request.post(entityPath, {
          data: { kind: "place", name: chosenCard },
        })
      ).status(),
    ).toBe(201);
    expect(
      (
        await page.request.post(entityPath, {
          data: { kind: "item", name: omittedCard },
        })
      ).status(),
    ).toBe(201);
    const parent = await page.request.post(outlinePath, {
      data: { title: chapter },
    });
    expect(parent.status()).toBe(201);
    const { id: parentId } =
      (await parent.json()) as components["schemas"]["NodeDetail"];
    expect(
      (
        await page.request.post(outlinePath, {
          data: { title: beat, parent_id: parentId },
        })
      ).status(),
    ).toBe(201);
    await page.goto(`/p/${project.id}/transfer`);
    await expect(
      page.getByRole("heading", { name: messages.title }),
    ).toBeVisible();
    await expect(page.getByText(messages.exclusions)).toBeVisible();
    await snapshot(page, `${prefix}-whole-project`);
    const exportRegion = page.getByRole("region", {
      name: messages.export.replace("{{name}}", name),
    });
    const importRegion = page.getByRole("region", {
      name: messages.import,
      exact: true,
    });
    const exportBox = await exportRegion.boundingBox();
    const importBox = await importRegion.boundingBox();
    const contentWidth =
      (importBox?.x ?? 0) + (importBox?.width ?? 0) - (exportBox?.x ?? 0);
    expect(contentWidth).toBeCloseTo(width === 1366 ? 1160 : 1340, 0);
    expect(exportBox?.x).toBeCloseTo((width - contentWidth) / 2, 0);
    expect((exportBox?.width ?? 0) / (importBox?.width ?? 1)).toBeCloseTo(
      1.15,
      2,
    );
    if (locale === "en" && width === 1366) {
      await page.setViewportSize({ width: 1100, height });
      await expect(importRegion).toHaveCSS("border-inline-start-width", "0px");
      expect((await importRegion.boundingBox())?.x).toBe(
        (await exportRegion.boundingBox())?.x,
      );
      await page.setViewportSize({ width, height });
    }

    const format = page.getByRole("combobox", { name: messages.format });
    const scope = page.getByRole("combobox", { name: messages.scope });
    await expect(format).toHaveCSS("height", "40px");
    await expect(scope).toHaveCSS("height", "40px");
    const markdownDownload = page.getByRole("button", {
      name: messages.downloadMarkdown,
    });
    async function expectInitialView(control: Locator) {
      await page.evaluate(() => window.scrollTo(0, 0));
      const bounds = await control.boundingBox();
      expect(bounds).not.toBeNull();
      expect(bounds?.y).toBeGreaterThanOrEqual(0);
      expect(bounds?.height).toBeCloseTo(40, 0);
      expect((bounds?.y ?? height) + (bounds?.height ?? 0)).toBeLessThanOrEqual(
        height,
      );
    }
    if (byKeyboard) await format.press("End");
    else await format.selectOption("markdown");
    await expect(format).toHaveValue("markdown");
    await expect(format).toHaveAccessibleDescription(
      messages.markdownIncludesHidden,
    );
    await expectInitialView(markdownDownload);
    const mdEvent = page.waitForEvent("download");
    await activate(markdownDownload);
    expect((await mdEvent).suggestedFilename()).toBe("inkstage-project.md");
    if (byKeyboard) await scope.press("ArrowDown");
    else await scope.selectOption("node");
    await expect(scope).toHaveValue("node");
    await expect(
      page.getByRole("button", { name: messages.downloadMarkdown }),
    ).toBeDisabled();
    await activate(page.getByRole("button", { name: chapter }));
    await expectInitialView(markdownDownload);
    await snapshot(page, `${prefix}-node-selected`);
    const nodeEvent = page.waitForEvent("download");
    await activate(markdownDownload);
    const subtree = await nodeEvent;
    expect(subtree.suggestedFilename()).toBe("inkstage-node.md");
    expect(await readFile(await subtree.path(), "utf8")).toContain(beat);
    if (byKeyboard) await scope.press("End");
    else await scope.selectOption("entities");
    await expect(scope).toHaveValue("entities");
    await expect(
      page.getByRole("button", { name: messages.downloadMarkdown }),
    ).toBeDisabled();
    await page
      .getByRole("combobox", { name: messages.cardKind })
      .selectOption("place");
    await activate(page.getByRole("button", { name: chosenCard }));
    await expectInitialView(markdownDownload);
    await snapshot(page, `${prefix}-cards-selected`);
    const cardDownload = page.waitForEvent("download");
    await activate(markdownDownload);
    const cards = await cardDownload;
    expect(cards.suggestedFilename()).toBe("inkstage-entities.md");
    const cardContent = await readFile(await cards.path(), "utf8");
    expect(cardContent).toContain(chosenCard);
    expect(cardContent).not.toContain(omittedCard);
    if (byKeyboard) await scope.press("Home");
    else await scope.selectOption("project");
    const history = page.getByRole("checkbox", { name: messages.history });
    if (byKeyboard) {
      await format.press("Home");
      await history.press("Space");
    } else {
      await format.selectOption("bundle");
      await history.check();
    }
    const bundleDownload = page.getByRole("button", {
      name: messages.downloadBundle,
    });
    await expectInitialView(bundleDownload);
    const jsonEvent = page.waitForEvent("download");
    await activate(bundleDownload);
    expect((await jsonEvent).suggestedFilename()).toBe("inkstage-project.json");
    await snapshot(page, `${prefix}-bundle-ready`);

    await activate(page.getByRole("button", { name: messages.copyTitle }));
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    const copyName = chinese
      ? "雨后旧车站 · 另一条路"
      : "The Station on a Different Road";
    await dialog
      .getByRole("textbox", { name: messages.copyName })
      .fill(copyName);
    await snapshot(page, `${prefix}-copy-dialog`);
    const importResult = page.waitForResponse(
      (response) => new URL(response.url()).pathname === "/api/projects/import",
    );
    await activate(dialog.getByRole("button", { name: messages.copyConfirm }));
    const response = await importResult;
    expect(response.status()).toBe(201);
    const copied =
      (await response.json()) as components["schemas"]["ImportResult"];
    expect(copied.project_id).not.toBe(project.id);
    const copyResponse = await page.request.get(
      `/api/projects/${copied.project_id}`,
    );
    expect(await copyResponse.json()).toMatchObject({ name: copyName });
    await expect(
      page.getByText(messages.copyCreated.replace("{{name}}", copyName)),
    ).toBeVisible();
    await snapshot(page, `${prefix}-copy-created`);
  });
}

test("warns that a real exported file exceeds the import limit", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await signIn(page, "en");
  const imported = await page.request.post("/api/projects/import", {
    data: {
      format: "inkstage.bundle",
      format_version: 1,
      project: { name: "The Harbor Atlas", writing_language: "en" },
      rules: Array.from({ length: 200 }, (_, index) => ({
        id: randomUUID(),
        text: `Invented harbor rule ${index + 1}`,
        applies_to: "logic",
      })),
    },
  });
  expect(imported.status()).toBe(201);
  const { project_id: id } =
    (await imported.json()) as components["schemas"]["ImportResult"];
  const extra = await page.request.post(`/api/projects/${id}/rules`, {
    data: {
      text: "Keep the lantern beside the dock.",
      applies_to: "logic",
    } satisfies components["schemas"]["ProjectRuleCreate"],
  });
  expect(extra.status()).toBe(201);
  await page.goto(`/p/${id}/transfer`);
  await page.getByRole("button", { name: en.downloadBundle }).click();
  await expect(page.getByText(en.tooLarge)).toBeVisible();
  await expect(
    page.getByRole("button", { name: en.downloadAnyway }),
  ).toBeVisible();
  await expect(page.getByText(en.limitRules)).toBeVisible();
  await snapshot(page, "en-1366x768-import-size-warning");
});

test("chooses a named path from hundreds of nodes without leaving the first view", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1366, height: 768 });
  await signIn(page, "zh-CN");
  const created = await page.request.post("/api/projects", {
    data: {
      name: "水路旧图",
      writing_language: "zh-CN",
    } satisfies components["schemas"]["ProjectCreate"],
  });
  expect(created.status()).toBe(201);
  const project =
    (await created.json()) as components["schemas"]["ProjectOutput"];
  for (let volume = 1; volume <= 6; volume++) {
    const response = await page.request.post(
      `/api/projects/${project.id}/outline/nodes/bulk`,
      {
        data: {
          nodes: [
            {
              title: `第 ${volume} 卷`,
              state: "rough",
              pinned: false,
              children: Array.from({ length: 100 }, (_, index) => ({
                state: "rough",
                pinned: false,
                title: index === 99 ? "雨夜渡口" : `第 ${index + 1} 章`,
              })),
            },
          ],
        } satisfies components["schemas"]["OutlineBulk"],
      },
    );
    expect(response.status()).toBe(201);
  }
  await page.goto(`/p/${project.id}/transfer`);
  await page
    .getByRole("combobox", { name: zh.format })
    .selectOption("markdown");
  await page.getByRole("combobox", { name: zh.scope }).selectOption("node");
  const list = page.getByRole("region", { name: zh.nodes });
  const rows = list.getByRole("button");
  await expect(rows).toHaveCount(606);
  const search = page.getByRole("searchbox", { name: zh.nodeSearch });
  await search.press("Tab");
  await expect(rows.first()).toBeFocused();
  await page.keyboard.press("End");
  await expect(rows.last()).toBeFocused();
  await expect(rows.last()).toHaveAccessibleDescription("第 6 卷 › 雨夜渡口");
  await page.keyboard.press("Enter");
  await expect(
    page.getByText(zh.selectedNode.replace("{{title}}", "第 6 卷 › 雨夜渡口")),
  ).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: zh.clearNode })).toBeFocused();
  const download = page.getByRole("button", { name: zh.downloadMarkdown });
  await expect(download).toBeInViewport({ ratio: 1 });
  await search.fill("雨夜渡口");
  await expect(rows).toHaveCount(6);
  await expect(rows.first()).toHaveAccessibleDescription("第 1 卷 › 雨夜渡口");
  await expect(rows.last()).toHaveAccessibleDescription("第 6 卷 › 雨夜渡口");
  await snapshot(page, "zh-CN-1366x768-many-node-search");
});

test("reports a card that disappeared and redirects an ended session before download", async ({
  page,
}) => {
  await signIn(page, "en");
  const created = await page.request.post("/api/projects", {
    data: {
      name: "Harbor experiments",
      writing_language: "en",
    } satisfies components["schemas"]["ProjectCreate"],
  });
  const { id } =
    (await created.json()) as components["schemas"]["ProjectOutput"];
  const path = `/api/projects/${id}/entities`;
  const response = await page.request.post(path, {
    data: { kind: "item", name: "Paper lantern" },
  });
  expect(response.status()).toBe(201);
  const card = (await response.json()) as components["schemas"]["EntityOutput"];
  await page.goto(`/p/${id}/transfer`);
  await page
    .getByRole("combobox", { name: en.format })
    .selectOption("markdown");
  await page.getByRole("combobox", { name: en.scope }).selectOption("entities");
  await page.getByRole("button", { name: card.name }).click();
  expect((await page.request.delete(`${path}/${card.id}`)).ok()).toBe(true);
  await page.getByRole("button", { name: en.downloadMarkdown }).click();
  await expect(page.getByText(en.cardsUnavailable)).toBeVisible();
  await page.getByRole("combobox", { name: en.scope }).selectOption("project");
  await page.getByRole("combobox", { name: en.format }).selectOption("bundle");
  await page.request.post("/api/auth/logout");
  await page.getByRole("button", { name: en.downloadBundle }).click();
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(
    page.getByText("Your sign-in has ended. Sign in again to continue."),
  ).toBeVisible();
});
