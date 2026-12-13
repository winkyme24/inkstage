import { expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import labels from "../src/locales/zh-CN/book.json" with { type: "json" };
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
  for (const title of ["灯塔换灯", "木筏靠岸", "天色转晴"]) {
    const added = await page.request.post(api + "/scenes", {
      data: { title, placement: { placed: true } },
    });
    await expect(added).toBeOK();
    const scene = (await added.json()) as Schema["SceneDetail"];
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
    page.getByText(labels.report.missing.replace("{{count}}", "1").trim()),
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
  await save.click();
  await expect(page.getByRole("heading", { name: /入海/u })).toBeVisible();
  await page.getByRole("button", { name: "木筏靠岸", exact: true }).click();
  await page.getByRole("button", { name: labels.contents.joinChapter }).click();
  await expect(modal).toContainText("灯塔换灯");
  await modal.getByRole("button", { name: labels.editor.apply }).click();
  await save.click();
  await expect(page.getByText(labels.editor.saved)).toBeVisible();
  await page.getByText(labels.settings.title, { exact: true }).click();
  await page
    .getByRole("heading", { name: labels.navigation })
    .scrollIntoViewIfNeeded();
  await capture("contents");

  await page
    .getByRole("button", { name: labels.export.txt, exact: true })
    .click();
  await expect(
    modal.getByRole("heading", { name: labels.report.title }),
  ).toBeVisible();
  await capture("export-report");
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
  await capture("layout-conflict");
});
