import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import labels from "../src/locales/zh-CN/book.json" with { type: "json" };
import drafts from "../src/locales/zh-CN/drafts.json" with { type: "json" };
import scenes from "../src/locales/zh-CN/scenes.json" with { type: "json" };
import { test } from "./support/smoke";

type Schema = components["schemas"];

test("reviews and exports a book, and keeps layout edits when a scene moves", async ({
  page,
}) => {
  test.setTimeout(150_000);
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account unavailable.");
  await expect(
    await page.request.post("/api/auth/login", {
      data: { email: email.replace("@", "+book@"), password },
    }),
  ).toBeOK();
  await expect(
    await page.request.post("/api/auth/password", {
      data: { current_password: password, new_password: password + "-book" },
    }),
  ).toBeOK();
  await expect(
    await page.request.patch("/api/me", { data: { locale: "zh-CN" } }),
  ).toBeOK();
  const created = await page.request.post("/api/projects", {
    data: { name: "水边的灯塔", writing_language: "zh-CN" },
  });
  await expect(created).toBeOK();
  const { id } = (await created.json()) as Schema["ProjectOutput"];
  const project = "/p/" + id;
  const api = "/api/projects/" + id;
  const sceneIds = new Map<string, string>();
  for (const title of ["灯塔换灯", "木筏靠岸", "天色转晴"]) {
    const added = await page.request.post(api + "/scenes", {
      data: { title, placement: { placed: true } },
    });
    await expect(added).toBeOK();
    const scene = (await added.json()) as Schema["SceneDetail"];
    sceneIds.set(title, scene.id);
    if (title === "木筏靠岸") continue;
    const draft = await page.request.put(`${api}/scenes/${scene.id}/draft`, {
      data: { revision: 0, text: "水边吹来一阵暖风，船灯一盏盏亮了。" },
    });
    await expect(draft).toBeOK();
    const saved = (await draft.json()) as Schema["DraftResponse"];
    await expect(
      await page.request.put(`${api}/scenes/${scene.id}/chosen`, {
        data: { draft_revision: saved.revision },
      }),
    ).toBeOK();
  }

  async function capture(name: string, target = page) {
    const folder = process.env.INKSTAGE_BOOK_SCREENSHOTS;
    for (const [width, height] of [
      [1366, 768],
      [1920, 1080],
      [1050, 768],
    ] as const) {
      await target.setViewportSize({ width, height });
      expect(
        await target.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      if (folder) {
        await mkdir(folder, { recursive: true });
        await target.screenshot({
          path: join(folder, `zh-CN-${width}-${name}.png`),
        });
      }
    }
  }

  await page.goto(project + "/book");
  const save = page.getByRole("button", {
    name: labels.editor.save,
    exact: true,
  });
  const modal = page.getByRole("dialog");
  await expect(
    page.getByRole("heading", { name: labels.navigation }),
  ).toBeVisible();
  await expect(
    page.getByText(labels.report.missingPlaceholder.replace("{{count}}", "1")),
  ).toBeVisible();
  await page.getByText(labels.settings.title, { exact: true }).click();
  const bookTitle = page.getByRole("textbox", {
    name: labels.settings.bookTitle,
  });
  await bookTitle.fill("灯塔小记");
  await save.click();
  await expect(page.getByText(labels.editor.saved)).toBeVisible();
  await page
    .getByRole("button", { name: labels.contents.chapterStart, exact: true })
    .click();
  await modal
    .getByRole("checkbox", { name: labels.editor.startVolume })
    .check();
  await modal
    .getByRole("textbox", { name: labels.editor.volumeHeading })
    .fill("入海");
  await modal.getByRole("button", { name: labels.editor.apply }).click();
  await expect(
    page.getByRole("heading", { name: "入海", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText(labels.contents.unsaved, { exact: true }).first(),
  ).toBeVisible();
  let receivedSave!: () => void;
  let releaseSave!: () => void;
  const saveReceived = new Promise<void>((resolve) => {
    receivedSave = resolve;
  });
  const saveReleased = new Promise<void>((resolve) => {
    releaseSave = resolve;
  });
  const layoutUrl = `**${api}/outputs/novel/layout`;
  let held = false;
  await page.route(layoutUrl, async (route) => {
    if (held || route.request().method() !== "PUT") {
      await route.continue();
      return;
    }
    held = true;
    const response = await route.fetch();
    receivedSave();
    await saveReleased;
    await route.fulfill({ response });
  });
  await save.click();
  try {
    await saveReceived;
    await page.getByRole("button", { name: "木筏靠岸", exact: true }).click();
    await page
      .getByRole("button", { name: labels.contents.joinChapter })
      .click();
    await expect(modal).toContainText("灯塔换灯");
    await modal.getByRole("button", { name: labels.editor.apply }).click();
    await expect(save).toBeDisabled();
  } finally {
    releaseSave();
  }
  await expect(save).toBeEnabled();
  await page.unroute(layoutUrl);
  await save.click();
  await expect(page.getByText(labels.editor.saved)).toBeVisible();
  await page.getByText(labels.settings.title, { exact: true }).click();
  await page
    .getByRole("heading", { name: labels.navigation })
    .scrollIntoViewIfNeeded();
  await capture("contents");

  await page.getByRole("button", { name: /^范围 · 全书/u }).click();
  await modal
    .getByRole("combobox", { name: labels.export.first })
    .selectOption(sceneIds.get("天色转晴")!);
  await modal
    .getByRole("combobox", { name: labels.export.last })
    .selectOption(sceneIds.get("天色转晴")!);
  await modal.getByRole("button", { name: labels.editor.apply }).click();
  const requestedRange = page.waitForRequest((request) => {
    const url = new URL(request.url());
    return (
      url.pathname === `${api}/outputs/novel/report` &&
      url.searchParams.get("format") === "markdown"
    );
  });
  await page
    .getByRole("button", { name: /^Markdown .*第二章.*天色转晴/u })
    .click();
  const { searchParams } = new URL((await requestedRange).url());
  expect(searchParams.get("first_scene")).toBe(sceneIds.get("天色转晴"));
  expect(searchParams.get("last_scene")).toBe(sceneIds.get("天色转晴"));
  await expect(
    modal.getByRole("heading", { name: /^Markdown · 第二章.*天色转晴/u }),
  ).toBeVisible();
  await expect(
    modal.getByRole("button", { name: labels.export.download }),
  ).toBeEnabled();
  await expect(modal.getByText(/木筏靠岸/u)).toHaveCount(0);
  await modal.getByRole("button", { name: "关闭", exact: true }).click();
  await page.getByRole("button", { name: "天色转晴", exact: true }).click();
  await page
    .getByRole("button", { name: labels.contents.joinChapter, exact: true })
    .click();
  await modal.getByRole("button", { name: labels.editor.apply }).click();
  await save.click();
  await expect(page.getByRole("alert")).toContainText(
    labels.export.rangeChanged,
  );
  await expect(
    page.getByRole("button", { name: /^Markdown .*重新选择范围/u }),
  ).toBeDisabled();
  await page
    .getByRole("button", { name: labels.contents.startChapter, exact: true })
    .click();
  await modal.getByRole("button", { name: labels.editor.apply }).click();
  await save.click();
  await page.getByRole("button", { name: /^范围 · 第二章.*天色转晴/u }).click();
  await modal
    .getByRole("combobox", { name: labels.export.first })
    .selectOption("");
  await modal.getByRole("button", { name: labels.editor.apply }).click();
  await page.getByRole("button", { name: /^纯文本 .*全书/u }).click();
  await expect(modal.getByText(/【此处缺：木筏靠岸】/u)).toBeVisible();
  await expect(
    modal.getByRole("button", { name: "查看木筏靠岸", exact: true }),
  ).toBeVisible();
  await capture("export-report");
  await modal
    .getByRole("button", { name: "查看木筏靠岸", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "木筏靠岸", exact: true }),
  ).toHaveAttribute("aria-current", "true");
  await page.getByRole("button", { name: /^纯文本 .*全书/u }).click();
  const download = page.waitForEvent("download");
  await modal.getByRole("button", { name: labels.export.download }).click();
  expect((await download).suggestedFilename()).toBe("灯塔小记.txt");
  await expect(modal).toBeHidden();

  const elsewhere = await page.context().newPage();
  await elsewhere.goto(project + "/scenes");
  await elsewhere
    .getByRole("button", { name: scenes.delete, exact: true })
    .click();
  await elsewhere
    .getByRole("dialog")
    .getByRole("button", { name: scenes.delete, exact: true })
    .click();
  await expect(elsewhere.getByText(/现在从『木筏靠岸』开始/u)).toBeVisible();
  await capture("chapter-transfer", elsewhere);
  await elsewhere
    .getByRole("button", { name: scenes.recentlyDeleted, exact: true })
    .click();
  await elsewhere
    .getByRole("button", { name: scenes.restore, exact: true })
    .click();
  await elsewhere
    .getByRole("dialog")
    .getByRole("button", { name: scenes.restore, exact: true })
    .click();
  await expect(elsewhere.getByText(/原来的排版标记已恢复/u)).toBeVisible();
  const restored = elsewhere
    .getByRole("region", { name: scenes.readingOrder })
    .getByRole("button", { name: "灯塔换灯", exact: true });
  await expect(restored).toHaveAttribute("aria-current", "true");
  await expect(
    elsewhere.getByRole("heading", { name: "灯塔换灯", exact: true }),
  ).toBeVisible();
  await capture("marks-restored", elsewhere);
  await page.reload();
  await page.getByText(labels.settings.title, { exact: true }).click();
  await page
    .getByRole("textbox", { name: labels.settings.author })
    .fill("本窗口作者");
  await elsewhere.goto(project + "/scenes");
  await elsewhere
    .getByRole("button", { name: scenes.adjust, exact: true })
    .click();
  await elsewhere
    .getByRole("button", {
      name: scenes.moveDownNamed.replace("{{title}}", "灯塔换灯"),
      exact: true,
    })
    .click();
  await expect(elsewhere.getByText(/现在从『木筏靠岸』开始/u)).toBeVisible();
  await elsewhere.close();
  await page.reload();
  await page.getByText(labels.settings.title, { exact: true }).click();
  await expect(
    page.getByRole("textbox", { name: labels.settings.author }),
  ).toHaveValue("本窗口作者");
  await save.click();
  await expect(
    page.getByRole("heading", { name: labels.editor.conflict }),
  ).toBeVisible();
  await expect(page.getByText("本窗口作者", { exact: true })).toBeVisible();
  await expect(
    modal.getByText(labels.editor.blank, { exact: true }),
  ).toBeVisible();
  await capture("layout-conflict");
  const folder = process.env.INKSTAGE_BOOK_SCREENSHOTS;
  if (folder) {
    await modal
      .getByRole("button", { name: drafts.keepCurrent, exact: true })
      .click();
    await expect(modal).toBeHidden();
    const large = await page.context().newPage();
    await captureLargeBook(large, project, api, folder);
    await large.close();
  }
});

async function captureLargeBook(
  page: Page,
  project: string,
  api: string,
  folder: string,
) {
  const output = `${api}/outputs/novel`;
  const response = await page.request.get(`${output}/layout`);
  await expect(response).toBeOK();
  const layout = (await response.json()) as Schema["LayoutResponse"];
  const titles = [
    "岸边的雾散了",
    "索桥那头亮起第一盏灯",
    "等守夜人收齐每一封寄往界河上游的回信",
    "最后一班驳船靠岸",
  ];
  const volumeHeadings = [
    "第一卷 海边的旧驿站",
    "第二卷 潮汛将至",
    "第三卷 逆流而上",
    "第四卷 入夜渡河",
  ];
  const gaps = new Set([3, 124, 126, 129, 250, 400]);
  const sceneId = (number: number) => `visual-chapter-${number}`;
  const summary = (
    id: string,
    title: string,
    narrative_pos: number,
  ): Schema["SceneSummary"] => ({
    id,
    title,
    narrative_pos,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    revision: 1,
    status: "idea",
    chosen_version_id: null,
    chosen_unfinished: false,
    draft_differs: false,
    deleted_at: null,
  });
  const chapters = Array.from({ length: 500 }, (_, index) => {
    const number = index + 1;
    const volume = Math.floor(index / 125);
    const id = sceneId(number);
    const sceneTitle = titles[index % titles.length]!;
    return {
      scene_id: id,
      scenes: number === 126 ? [id, "visual-join"] : [id],
      heading: `第${number}章 ${sceneTitle}`,
      volume_id: sceneId(volume * 125 + 1),
      volume_heading: volumeHeadings[volume]!,
      sceneTitle,
      characters: gaps.has(number) ? 0 : 827 + index,
    };
  });
  const data = chapters.map(({ scene_id, sceneTitle, characters }, index) => ({
    ...summary(scene_id, sceneTitle, (index + 1) * 1024),
    chosen_version_id: characters ? `chosen-${scene_id}` : null,
    chosen_unfinished: index === 126,
  }));
  data.splice(
    126,
    0,
    summary("visual-join", "鼓楼后的渡口", 126 * 1024 + 200),
    summary("visual-excluded", "传错名字的信札", 126 * 1024 + 400),
  );
  layout.marks = [
    { scene_id: "visual-join", left_out: false, start: "join" },
    { scene_id: "visual-excluded", left_out: true },
  ];
  await page.route(
    (url) => url.pathname === `${api}/scenes`,
    async (route) => route.fulfill({ json: data }),
  );
  await page.route(`**${output}/layout`, async (route) =>
    route.fulfill({ json: layout }),
  );
  await page.route(
    (url) => url.pathname === `${output}/report`,
    async (route) => {
      const query = new URL(route.request().url()).searchParams;
      const from = query.has("first_scene")
        ? chapters.findIndex(
            ({ scene_id }) => scene_id === query.get("first_scene"),
          ) + 1
        : 1;
      const to = query.has("last_scene")
        ? chapters.findIndex(
            ({ scene_id }) => scene_id === query.get("last_scene"),
          ) + 1
        : chapters.length;
      const selected = chapters.slice(from - 1, to);
      const report: Schema["OutputReport"] = {
        missing_text: "placeholder",
        characters: selected.reduce(
          (sum, chapter) => sum + chapter.characters,
          0,
        ),
        contents: selected.map(
          ({ scene_id, heading, scenes, volume_id, volume_heading }) => ({
            scene_id,
            heading,
            scenes,
            volume_id,
            volume_heading,
          }),
        ),
        chapters: selected.map(({ scene_id, characters }) => ({
          scene_id,
          characters,
        })),
        not_chosen: [...gaps]
          .filter((number) => number >= from && number <= to)
          .map(sceneId)
          .concat(from <= 126 && to >= 126 ? ["visual-join"] : []),
        left_out: from <= 126 && to >= 126 ? ["visual-excluded"] : [],
        unfinished: from <= 127 && to >= 127 ? [sceneId(127)] : [],
      };
      await route.fulfill({ json: report });
    },
  );

  const viewport = [
    [1366, 768],
    [1920, 1080],
  ] as const;
  for (const [width, height] of viewport) {
    await page.setViewportSize({ width, height });
    await page.goto(`${project}/book`);
    const jump = page.getByRole("combobox", {
      name: labels.contents.jumpChapter,
    });
    await expect(jump.locator("option")).toHaveCount(501);
    await expect(
      page
        .getByRole("combobox", { name: labels.contents.jumpVolume })
        .locator("option"),
    ).toHaveCount(5);
    await jump.selectOption(sceneId(126));
    await expect(
      page
        .locator(`#book-scene-${sceneId(126)} [data-book-row] button`)
        .first(),
    ).toHaveAttribute("aria-current", "true");
    await expect(
      page.getByRole("heading", { name: volumeHeadings[1], exact: true }),
    ).toBeInViewport();
    expect(
      await page
        .locator(`#book-scene-${sceneId(126)}`)
        .evaluate((row) => row.parentElement?.parentElement?.scrollTop),
    ).toBeGreaterThan(0);
    expect(
      await page
        .locator("#book-reading-tools")
        .evaluate((pane) => pane.scrollTop),
    ).toBe(0);
    await page.screenshot({
      path: join(folder, `zh-CN-${width}-500-chapters.png`),
    });

    const modal = page.getByRole("dialog");
    await page.getByRole("button", { name: /^范围 · 全书/u }).click();
    await modal
      .getByRole("combobox", { name: labels.export.first })
      .selectOption(sceneId(124));
    await modal
      .getByRole("combobox", { name: labels.export.last })
      .selectOption(sceneId(128));
    await modal.getByRole("button", { name: labels.editor.apply }).click();
    await page
      .getByRole("button", { name: /^纯文本 .*第124章.* 至 第128章/u })
      .click();
    await expect(modal.getByText(/【此处缺：鼓楼后的渡口】/u)).toBeVisible();
    await expect(modal.getByText(/传错名字的信札/u)).toBeVisible();
    const heading = await modal
      .getByRole("heading", { name: /^纯文本/u })
      .boundingBox();
    const close = await modal
      .getByRole("button", { name: "关闭", exact: true })
      .boundingBox();
    expect(close?.x ?? 0).toBeGreaterThan(heading?.x ?? 0);
    expect(close?.y ?? Infinity).toBeLessThan(
      (heading?.y ?? 0) + (heading?.height ?? 0) / 2,
    );
    await page.screenshot({
      path: join(folder, `zh-CN-${width}-500-range.png`),
    });
  }
  await page.goto(`${project}/book`);
  await page.setViewportSize({ width: 1180, height: 768 });
  await expect(
    page.getByRole("link", { name: /^核对与导出/u }),
  ).toBeInViewport();
}
