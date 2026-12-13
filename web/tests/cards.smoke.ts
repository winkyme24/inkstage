import { expect, type Locator, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const artifacts = process.env.INKSTAGE_CARDS_SCREENSHOTS;
const testProjects = new WeakMap<Page, string>();
const name = "沈芦生";
const texts = {
  en: {
    history: "Version history",
    revision: "Revision 3",
    back: "Back to card",
    restoreVersion: "Restore this revision",
    delete: "Delete",
    trash: "Recently deleted",
    restore: "Restore",
    search: "Search cards",
    summary: "Summary",
    create: "＋ New card",
    kind: "Kind",
    name: "Name",
    save: "Save",
    historyExtras: "Relations and extra fields",
    missing: "Missing reference",
    relations: "Relations · 1 missing reference",
    loreSources: "Provenance and sources",
    loreKind: "Lore",
    secret: "Keep this card private",
    sourceTitle: "Source title",
  },
  "zh-CN": {
    history: "历史版本",
    revision: "第 3 版",
    back: "返回卡片",
    restoreVersion: "恢复这个版本",
    delete: "删除",
    trash: "最近删除",
    restore: "恢复",
    search: "搜索卡片",
    summary: "简介",
    create: "＋ 新建卡片",
    kind: "类别",
    name: "名称",
    save: "保存",
    historyExtras: "关系与补充字段",
    missing: "引用缺失",
    relations: "关系 · 1 处引用缺失",
    loreSources: "出处与来源",
    loreKind: "设定",
    secret: "整张卡片保密",
    sourceTitle: "来源标题",
  },
} as const;

async function checkRowHover(selected: Locator, other: Locator) {
  await other.hover();
  await expect(other).toHaveCSS("background-color", "rgb(246, 241, 234)");
  await selected.hover();
  await expect(selected).toHaveCSS("background-color", "rgb(224, 214, 226)");
  await expect(selected).toHaveCSS("font-weight", "700");
  await expect(selected).toHaveCSS("text-decoration-line", "none");
}

async function screenshot(page: Page, title: string) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  if (artifacts) {
    await mkdir(artifacts, { recursive: true });
    await page.screenshot({ path: join(artifacts, title + ".png") });
  }
}

test.afterEach(async ({ page }) => {
  try {
    const project = testProjects.get(page);
    if (project)
      await expect(
        await page.request.delete(`/api/projects/${project}`),
      ).toBeOK();
  } finally {
    const response = await page.request.patch("/api/me", {
      data: { locale: "en" },
    });
    if (response.status() !== 401) await expect(response).toBeOK();
  }
});

for (const [locale, labels] of Object.entries(texts)) {
  test(`edits and recovers cards against SQLite in ${locale}`, async ({
    page,
  }) => {
    test.setTimeout(150_000);
    await expect(
      await page.request.post("/api/auth/login", {
        data: {
          email: process.env.INKSTAGE_SMOKE_EMAIL,
          password: process.env.INKSTAGE_SMOKE_PASSWORD,
        },
      }),
    ).toBeOK();
    await expect(
      await page.request.patch("/api/me", { data: { locale } }),
    ).toBeOK();
    const created = await page.request.post("/api/projects", {
      data: { name: "潮声旧录", writing_language: "zh-CN" },
    });
    await expect(created).toBeOK();
    const project =
      (await created.json()) as components["schemas"]["ProjectOutput"];
    testProjects.set(page, project.id);
    const api = `/api/projects/${project.id}/entities`;
    async function add(
      kind: string,
      title: string,
      changes: Record<string, unknown> = {},
    ) {
      const reply = await page.request.post(api, {
        data: { kind, name: title, ...changes },
      });
      await expect(reply).toBeOK();
      return (await reply.json()) as components["schemas"]["EntityOutput"];
    }
    const missing = await add("faction", "旧河灯社");
    await add("character", "裴秋槐");
    const lead = await add("character", name, {
      aliases: ["芦师傅", "沈二"],
      summary: "南堤夜渡的船工",
      data: {
        persona: {
          role: "南堤夜渡的船工",
          temperament: "寡言，遇事总先看水势",
          goals: "把药箱送过涨水的河口",
          appearance: "袖口常沾着晒干的盐霜",
          voice: "报时只说更次",
          background: "家里三代摆渡，认得南堤每一块石阶。",
        },
        true_self: {
          identity: "替河灯社保管渡口旧账",
          motive: "护住失火那年的名册",
          hides: "涨水时，他把空船系在无字碑旁。",
        },
        relations: [{ entity_id: missing.id, label: "曾替社里保管旧账" }],
        extra_fields: { 旧物: "一只没有钟舌的铜铃" },
      },
    });
    await add("character", "纪闻棠");
    await add("place", "南堤旧埠");
    await add("place", "清水桥");
    await add("faction", "修舟行");
    await add("lore", "夜渡灯号", {
      provenance: "invented",
      sources: [{ title: "渡口值夜簿", locator: "卷二，第七页" }],
      secret: true,
      data: { content: "入夜后，渡船以两明一暗的灯号报平安。" },
    });
    await expect(await page.request.delete(`${api}/${missing.id}`)).toBeOK();
    for (const [revision, summary, note] of [
      [1, "熟悉南堤的渡船人", "补了一句作者说明。"],
      [2, "为南堤守最后一班船", "给他多留一件需要办成的事。"],
      [3, "南堤夜渡的船工", "核对说话和身份。"],
    ] as const) {
      await expect(
        await page.request.patch(`${api}/${lead.id}`, {
          data: { revision, summary, note },
        }),
      ).toBeOK();
    }
    const cards = `/p/${project.id}/cards`;
    for (const width of [1366, 1920]) {
      await page.setViewportSize({
        width,
        height: width === 1366 ? 768 : 1080,
      });
      await page.goto(cards);
      const selected = page.getByRole("button", { name, exact: true });
      await selected.focus();
      await page.keyboard.press("Enter");
      await expect(
        page.getByRole("heading", { name, exact: true }),
      ).toBeVisible();
      await expect(selected).toBeFocused();
      await expect(
        page.getByLabel(labels.summary, { exact: true }),
      ).toHaveValue("南堤夜渡的船工");
      await page.getByRole("heading", { name, exact: true }).click();
      await expect(
        page.getByText(labels.relations, { exact: true }),
      ).toBeVisible();
      await checkRowHover(
        selected,
        page.getByRole("button", { name: "裴秋槐", exact: true }),
      );
      if (locale === "en" && width === 1366)
        await expect(page.getByRole("banner")).toHaveCSS("height", "66px");
      await screenshot(page, `${locale}-${width}-editor`);
      await page
        .getByRole("button", { name: labels.history, exact: true })
        .click();
      const chosenVersion = page.getByRole("button", {
        name: new RegExp(labels.revision, "u"),
      });
      await chosenVersion.click();
      const restoreVersion = page.getByRole("button", {
        name: labels.restoreVersion,
        exact: true,
      });
      await expect(restoreVersion).toBeVisible();
      await checkRowHover(
        chosenVersion,
        page.getByRole("button", {
          name: new RegExp(locale === "en" ? "Revision 4" : "第 4 版", "u"),
        }),
      );
      await screenshot(page, `${locale}-${width}-history`);
      const historyExtras = page.getByText(labels.historyExtras, {
        exact: true,
      });
      await historyExtras.click();
      await expect(
        page.getByText(labels.missing, { exact: true }),
      ).toBeVisible();
      await historyExtras.click();
      await restoreVersion.focus();
      await page.keyboard.press("Enter");
      await expect(page.getByRole("dialog")).toBeVisible();
      await screenshot(page, `${locale}-${width}-restore-version`);
      await page.keyboard.press("Escape");
      await page
        .getByRole("button", { name: labels.back, exact: true })
        .click();
      await page
        .getByRole("button", { name: labels.delete, exact: true })
        .click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await screenshot(page, `${locale}-${width}-delete`);
      await page.keyboard.press("Escape");
      await page
        .getByRole("button", { name: labels.loreKind, exact: true })
        .click();
      await page.getByRole("button", { name: "夜渡灯号", exact: true }).click();
      const sources = page.getByText(labels.loreSources, { exact: true });
      await expect(
        page.getByRole("checkbox", { name: labels.secret }),
      ).toBeChecked();
      await sources.click();
      await expect(page.getByLabel(labels.sourceTitle)).toHaveValue(
        "渡口值夜簿",
      );
      await screenshot(page, `${locale}-${width}-lore-sources`);
      await page.getByRole("button", { name, exact: true }).click();
    }
    await page
      .getByRole("button", { name: labels.delete, exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: labels.delete, exact: true })
      .click();
    await page.getByRole("button", { name: labels.trash, exact: true }).click();
    const deletedRow = page.getByRole("listitem").filter({ hasText: name });
    const restoreDeleted = deletedRow.getByRole("button", {
      name: labels.restore,
      exact: true,
    });
    await expect(restoreDeleted).toBeVisible();
    for (const [width, height] of [
      [1366, 768],
      [1920, 1080],
    ] as const) {
      await page.setViewportSize({ width, height });
      await screenshot(page, `${locale}-${width}-trash`);
    }
    await restoreDeleted.click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: labels.restore, exact: true })
      .click();
    await expect(deletedRow).toBeHidden();
    await page.getByRole("button", { name, exact: true }).click();
    await page
      .getByRole("button", { name: labels.history, exact: true })
      .click();
    await page
      .getByRole("button", { name: new RegExp(labels.revision, "u") })
      .click();
    await page
      .getByRole("button", { name: labels.restoreVersion, exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: labels.restoreVersion, exact: true })
      .click();
    await expect(page.getByLabel(labels.summary, { exact: true })).toHaveValue(
      "为南堤守最后一班船",
    );
    await page
      .getByRole("button", { name: labels.create, exact: true })
      .click();
    await page.getByLabel(labels.kind, { exact: true }).selectOption("item");
    await page.getByLabel(labels.name, { exact: true }).fill("盐纹灯匣");
    await page.reload();
    await expect(page.getByLabel(labels.kind, { exact: true })).toHaveValue(
      "item",
    );
    await expect(page.getByLabel(labels.name, { exact: true })).toHaveValue(
      "盐纹灯匣",
    );
    const editor = locale === "en" ? await page.context().newPage() : page;
    if (editor !== page) {
      await editor.goto(page.url());
      await editor.getByRole("button", { name: "Open draft" }).click();
      await expect(editor.getByLabel(labels.name, { exact: true })).toHaveValue(
        "盐纹灯匣",
      );
    }
    await editor
      .getByRole("button", { name: labels.save, exact: true })
      .click();
    await expect(
      editor.getByRole("heading", { name: "盐纹灯匣", exact: true }),
    ).toBeVisible();
    if (editor !== page) {
      await editor.close();
      await page.reload();
      await expect(page.getByLabel(labels.name, { exact: true })).toHaveValue(
        "盐纹灯匣",
      );
    }
    if (locale === "en") {
      // The CSS viewport of a 1366x768 window at 150% zoom.
      await page.setViewportSize({ width: 911, height: 512 });
      await page.goto(cards);
      await page.getByRole("button", { name, exact: true }).click();
      const cardName = page.getByLabel(labels.name, { exact: true });
      await expect(cardName).toBeInViewport();
      await expect
        .poll(async () => {
          const banner = await page.getByRole("banner").boundingBox();
          const heading = await page
            .getByRole("heading", { name, exact: true })
            .boundingBox();
          return Boolean(
            banner && heading && heading.y >= banner.y + banner.height,
          );
        })
        .toBe(true);
      const original = await page.request.get(`${api}/${lead.id}`);
      await expect(original).toBeOK();
      const { revision } =
        (await original.json()) as components["schemas"]["EntityOutput"];
      await screenshot(page, "en-150-percent-editor");

      const aliases = page.getByLabel("Aliases", { exact: true });
      await aliases.fill("沈二爷、");
      // Wait beyond the former autosave delay.
      await page.waitForTimeout(2600);
      await expect(aliases).toHaveValue("沈二爷、");
      await aliases.press("End");
      await page.keyboard.insertText("沈三");
      await expect(aliases).toHaveValue("沈二爷、沈三");

      await page
        .getByRole("button", { name: labels.delete, exact: true })
        .click();
      await expect(
        page.getByRole("dialog", { name: "Delete card?" }),
      ).toBeVisible();
      await page.keyboard.press("Escape");
      await page
        .getByLabel(labels.summary, { exact: true })
        .fill("守着南堤的灯");
      await page
        .getByRole("button", { name: labels.history, exact: true })
        .click();
      await page
        .getByRole("button", { name: labels.back, exact: true })
        .click();
      await expect(aliases).toHaveValue("沈二爷、沈三");

      await page.getByText(labels.relations, { exact: true }).click();
      await page.getByRole("button", { name: "Add relation" }).click();
      await page
        .getByRole("button", { name: "Choose related card" })
        .last()
        .click();
      const picker = page.getByRole("dialog", { name: "Choose related card" });
      await expect(picker).toBeVisible();
      await page.waitForTimeout(2600);
      await expect(picker).toBeVisible();
      await page.keyboard.press("Escape");
      await page
        .getByLabel("Relationship", { exact: true })
        .last()
        .fill("Fellow pilot");

      await page.getByText("Extra fields", { exact: true }).click();
      await page.getByRole("button", { name: "Add field" }).click();
      const field = page.getByLabel("Field name", { exact: true }).last();
      await page.waitForTimeout(2600);
      await expect(field).toHaveValue("");

      // Discard the unfinished rows, then save the aliases and the later note together.
      await page
        .getByRole("button", { name: "Discard draft", exact: true })
        .click();
      await page
        .getByRole("dialog", { name: "Discard this draft?" })
        .getByRole("button", { name: "Discard", exact: true })
        .click();
      await aliases.fill("沈二爷、沈三");
      const note = "Verified both aliases in the harbour register.";
      await page.getByLabel("Note for this revision (optional)").fill(note);
      await page
        .getByRole("button", { name: labels.save, exact: true })
        .click();
      await expect(
        page.getByText(`Revision ${revision + 1}`, { exact: true }),
      ).toBeVisible();
      const saved = await page.request.get(
        `${api}/${lead.id}/revisions/${revision + 1}`,
      );
      await expect(saved).toBeOK();
      expect(await saved.json()).toMatchObject({
        note,
        snapshot: { aliases: ["沈二爷", "沈三"] },
      });
      await page.setViewportSize({ width: 1920, height: 1080 });
      const other = await page.context().newPage();
      await other.setViewportSize({ width: 1920, height: 1080 });
      try {
        await other.goto(page.url());
        const localSummary = page.getByLabel(labels.summary, { exact: true });
        const otherSummary = other.getByLabel(labels.summary, { exact: true });
        await localSummary.fill("在北岸等第三班渡船。");
        await otherSummary.fill("到南堤清点信灯。");
        await other
          .getByRole("button", { name: labels.save, exact: true })
          .click();
        await expect(
          other.getByText(`Revision ${revision + 2}`, { exact: true }),
        ).toBeVisible();

        const save = page.getByRole("button", {
          name: labels.save,
          exact: true,
        });
        const conflict = page.getByRole("dialog");
        await save.click();
        await expect(conflict.getByText("在北岸等第三班渡船。")).toBeVisible();
        await expect(conflict.getByText("到南堤清点信灯。")).toBeVisible();
        await page.keyboard.press("Escape");
        await expect(conflict).toBeHidden();
        await expect(localSummary).toHaveValue("在北岸等第三班渡船。");
        await save.click();
        await expect(conflict).toBeVisible();
        await screenshot(page, "en-1920-conflict-reopened");
        await conflict.getByRole("button", { name: "Keep my draft" }).click();
        await expect(
          page.getByText(`Revision ${revision + 3}`, { exact: true }),
        ).toBeVisible();
        await other.reload();
        await expect(otherSummary).toHaveValue("在北岸等第三班渡船。");
      } finally {
        await other.close();
      }
    }
    if (artifacts) {
      for (let i = 0; i < 197; i += 1)
        await add("character", `渡口访客 ${i + 1}`);
      await page
        .getByRole("searchbox", { name: labels.search })
        .fill("渡口访客 197");
      await expect(
        page.getByRole("button", { name: "渡口访客 197", exact: true }),
      ).toBeVisible({ timeout: 5000 });
      await screenshot(page, `${locale}-1920-search-200`);
    }
  });
}
