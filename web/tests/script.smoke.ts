import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

type Schema = components["schemas"];

async function capture(page: Page, name: string) {
  const directory = process.env.INKSTAGE_SCRIPT_SCREENSHOTS;
  if (!directory) return;
  await mkdir(directory, { recursive: true });
  await page.screenshot({ path: join(directory, name + ".png") });
}

test("adapts a screenplay once, protects prose, checks changes and exports", async ({
  page,
}) => {
  test.setTimeout(180_000);
  page.setDefaultTimeout(15_000);
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account unavailable.");
  await expect(
    await page.request.post("/api/auth/login", {
      data: { email: email.replace("@", "+script@"), password },
    }),
  ).toBeOK();
  await expect(
    await page.request.post("/api/auth/password", {
      data: { current_password: password, new_password: password + "-script" },
    }),
  ).toBeOK();
  await expect(
    await page.request.patch("/api/me", { data: { locale: "zh-CN" } }),
  ).toBeOK();
  await expect(
    await page.request.post("/api/me/credentials", {
      data: {
        provider: "anthropic",
        label: "Screenplay smoke fixture",
        key: "invented-key",
        priority: 100,
        tier_models: { "text.fast": "sample", "text.strong": "sample" },
      } satisfies Schema["CredentialCreate"],
    }),
  ).toBeOK();
  const created = await page.request.post("/api/projects", {
    data: { name: "潮汐站", writing_language: "zh-CN" },
  });
  await expect(created).toBeOK();
  const { id } = (await created.json()) as Schema["ProjectOutput"];
  const api = `/api/projects/${id}`;
  const runUrl = `${api}/assist/runs`;
  const original = "旗绳绷紧了。\n\n站台上还没有人。";
  async function addScene(title: string, text?: string) {
    const response = await page.request.post(`${api}/scenes`, {
      data: { title, placement: { placed: true } },
    });
    await expect(response).toBeOK();
    const scene = (await response.json()) as Schema["SceneDetail"];
    const sceneApi = `${api}/scenes/${scene.id}`;
    if (text) {
      await expect(
        await page.request.put(sceneApi + "/draft", {
          data: { revision: 0, text },
        }),
      ).toBeOK();
      await expect(
        await page.request.put(sceneApi + "/chosen", {
          data: { draft_revision: 1 },
        }),
      ).toBeOK();
    }
    return { scene, sceneApi };
  }
  try {
    const { scene, sceneApi } = await addScene("站台等候", original);
    await addScene("无人上船");
    const excluded = await addScene("岸边独坐", "垂钓者收起了线。");
    for (let index = 4; index <= 10; index++)
      await addScene(
        `灯塔第 ${index} 场`,
        index === 5 ? "The wind cannot be filmed." : "风吹过空地。",
      );
    const layoutUrl = `${api}/outputs/screenplay/layout`;
    const layout = (await (
      await page.request.get(layoutUrl)
    ).json()) as Schema["LayoutResponse"];
    await expect(
      await page.request.put(layoutUrl, {
        data: {
          settings: layout.settings,
          revision: layout.revision,
          marks: [
            { scene_id: scene.id, start: "chapter", heading: "第一集　候船" },
            { scene_id: excluded.scene.id, left_out: true },
          ],
        },
      }),
    ).toBeOK();
    const writing = await page.request.get(api + "/writing");
    await expect(writing).toBeOK();
    await expect(
      await page.request.put(api + "/writing", {
        data: { ...(await writing.json()), scene_budget_usd: "0" },
      }),
    ).toBeOK();
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.addInitScript(() => {
      Object.defineProperty(Crypto.prototype, "randomUUID", {
        value: undefined,
      });
    });
    await page.goto(`/p/${id}/script?scene=${scene.id}`);
    await expect(page.getByRole("region", { name: "选定正文" })).toContainText(
      "旗绳绷紧了。",
    );
    await expect(page.getByText(/集没有选定剧本/u)).toBeVisible();
    const order = await page
      .getByRole("navigation", { name: "剧本阅读顺序" })
      .boundingBox();
    const source = await page
      .getByRole("region", { name: "选定正文" })
      .boundingBox();
    expect(order && source && order.x + order.width <= source.x).toBe(true);
    await capture(page, "01-unadapted-1366");
    const views = page.getByRole("navigation", { name: "剧本视图" });
    await views.getByRole("button", { name: "改稿", exact: true }).click();
    await expect(
      page.getByRole("textbox", { name: "剧本工作稿 · 我写的" }),
    ).toBeVisible();
    await views.getByRole("button", { name: "原文与剧本" }).click();
    await page.getByRole("button", { name: "改编接下来十场" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText("这一场还没有选定正文。")).toBeVisible();
    await expect(dialog.getByText("这次不收", { exact: true })).toBeVisible();
    await dialog
      .getByRole("combobox", { name: "模型档位" })
      .selectOption("fast");
    await expect(dialog.getByText("预计调用 8 次")).toBeVisible();
    await capture(page, "10-ten-before-1366");
    await dialog
      .getByRole("listitem")
      .filter({ hasText: "灯塔第 10 场" })
      .scrollIntoViewIfNeeded();
    await capture(page, "10-ten-before-1366-tail");
    await page.setViewportSize({ width: 1920, height: 1080 });
    await dialog.getByRole("listitem").first().scrollIntoViewIfNeeded();
    await capture(page, "10-ten-before-1920");
    await page.setViewportSize({ width: 1366, height: 768 });
    await dialog.getByRole("button", { name: "开始改编", exact: true }).click();
    await expect(
      dialog.getByRole("button", { name: "已到预算的场也改编" }),
    ).toBeVisible();
    await capture(page, "03-budget-1366");
    let accepted = 0;
    await page.route(`**${runUrl}`, async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      const response = await route.fetch();
      if (response.status() !== 202) return route.fulfill({ response });
      accepted++;
      return route.abort("failed");
    });
    await dialog.getByRole("button", { name: "已到预算的场也改编" }).click();
    const arriving = page.getByRole("region", { name: "正在改编 · 尚未选定" });
    await expect(arriving).toBeVisible();
    await expect(page.getByText(/墨台无法确认操作结果/u)).toHaveCount(0);
    await arriving.scrollIntoViewIfNeeded();
    await capture(page, "12-ten-running-1366");
    const result = page.getByRole("region", { name: "改编结果" });
    await expect(result).toBeVisible({ timeout: 40_000 });
    await expect(result.getByRole("listitem")).toHaveCount(10);
    await expect(result.getByRole("listitem").nth(1)).toContainText("无人上船");
    await expect(result.getByRole("listitem").nth(2)).toContainText("岸边独坐");
    await expect(result.getByRole("listitem").nth(4)).toContainText(
      "The voice needs a visible action.",
    );
    await expect(result.getByRole("listitem").first()).toContainText("0.00044");
    await result.scrollIntoViewIfNeeded();
    await capture(page, "11-ten-after-1366");
    await page.setViewportSize({ width: 1920, height: 1080 });
    await result.scrollIntoViewIfNeeded();
    await capture(page, "11-ten-after-1920");
    await page.setViewportSize({ width: 1366, height: 768 });
    await expect(result).toContainText("站台等候");
    await expect
      .poll(async () => {
        const rows = await page.request.get(runUrl + "?tool=screenplay_adapt");
        return ((await rows.json()) as Schema["RunListEntry"][]).map(
          ({ status }) => status,
        );
      })
      .toEqual(["succeeded"]);
    expect(accepted).toBe(1);
    const newScript = page.getByRole("region", {
      name: "新剧本 · 第 1 版 · 尚未选定",
    });
    await expect(newScript).toBeVisible();
    await expect(
      page.getByRole("button", { name: "再改编一版", exact: true }),
    ).toBeVisible();
    await page.reload();
    await expect(newScript).toBeVisible();
    await page.getByRole("button", { name: "选定", exact: true }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "选定", exact: true })
      .click();
    await expect(page.getByRole("region", { name: "选定剧本" })).toBeVisible();
    await page.getByRole("button", { name: "比稿", exact: true }).click();
    await capture(page, "05-compare-1366");
    await page
      .getByRole("navigation", { name: "剧本视图" })
      .getByRole("button", { name: "改稿", exact: true })
      .click();
    const scriptDraft = page.getByRole("textbox", {
      name: "剧本工作稿 · 改过的",
    });
    await expect(scriptDraft).toHaveValue(/旗绳轻碰木杆/u);
    const startingText = await scriptDraft.inputValue();
    const readScriptDraft = async () =>
      (await (
        await page.request.get(sceneApi + "/draft?format=screenplay")
      ).json()) as Schema["DraftResponse"];
    expect(await readScriptDraft()).toMatchObject({ revision: 0, text: "" });
    const chosen = (await (
      await page.request.get(sceneApi + "/adaptations/screenplay")
    ).json()) as Schema["ScreenplayState"];
    await scriptDraft.fill(startingText + "\n△ 远处的旗被风吹动。");
    await expect.poll(readScriptDraft).toMatchObject({
      parent_ids: [chosen.chosen_version_id],
      text: startingText + "\n△ 远处的旗被风吹动。",
    });
    await scriptDraft.fill("等。");
    await page.getByRole("button", { name: "选定工作稿", exact: true }).click();
    await expect(
      dialog.getByText(
        `选定稿有 ${Array.from(startingText).length} 字，工作稿有 2 字。`,
        { exact: false },
      ),
    ).toBeVisible();
    await dialog.getByRole("button", { name: "取消", exact: true }).click();
    await expect
      .poll(
        async () =>
          (
            (await (
              await page.request.get(sceneApi + "/draft?format=screenplay")
            ).json()) as Schema["DraftResponse"]
          ).text,
      )
      .toBe("等。");
    expect(
      (
        (await (
          await page.request.get(sceneApi + "/draft")
        ).json()) as Schema["DraftResponse"]
      ).text,
    ).toBe(original);
    await capture(page, "06-writing-1366");
    const newProse = await page.request.put(sceneApi + "/draft", {
      data: { revision: 1, text: original + "\n钟响了。" },
    });
    await expect(newProse).toBeOK();
    await expect(
      await page.request.put(sceneApi + "/chosen", {
        data: { draft_revision: (await newProse.json()).revision },
      }),
    ).toBeOK();
    await page.goto(`/p/${id}/script?scene=${scene.id}`);
    await expect(page.getByRole("button", { name: "仍然合适" })).toBeVisible();
    await expect(page.getByRole("region", { name: "选定剧本" })).toContainText(
      "第 4 行待核对",
    );
    await capture(page, "07-prose-changed-1366");
    await page.getByRole("button", { name: "仍然合适" }).click();
    await expect(page.getByText("已按当前选定正文核对剧本。")).toBeVisible();
    for (const [width, height] of [
      [1920, 1080],
      [660, 900],
    ] as const) {
      await page.setViewportSize({ width, height });
      await capture(page, `08-reading-${width}`);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(width);
    }
    await page.getByRole("button", { name: "Word", exact: true }).click();
    await expect(page.getByRole("dialog")).toContainText("8 场没有选定剧本。");
    await capture(page, "09-export-review-660");
    const download = page.waitForEvent("download");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "下载" })
      .click();
    expect((await download).suggestedFilename()).toBe("潮汐站.docx");

    await page.getByRole("button", { name: "再改编一版", exact: true }).click();
    await dialog.getByRole("button", { name: "开始改编", exact: true }).click();
    await expect(
      dialog.getByRole("button", { name: "仍改编这一场" }),
    ).toBeVisible();
    await dialog.getByRole("button", { name: "仍改编这一场" }).click();
    await expect(
      page.getByRole("region", { name: "新剧本 · 第 2 版 · 尚未选定" }),
    ).toBeVisible({ timeout: 25_000 });
    await result.getByText("以前的改编", { exact: true }).click();
    const earlier = result.getByRole("combobox", { name: "改编结果" });
    await expect(earlier.getByRole("option")).toHaveCount(2);
    await earlier.selectOption({ index: 1 });
    await expect(result).toContainText("The voice needs a visible action.");
    expect(accepted).toBe(2);
    await expect(page.getByText("导出用选定的第 1 版。")).toBeVisible();
    await page.getByRole("button", { name: "用作工作稿", exact: true }).click();
    await dialog
      .getByRole("button", { name: "用作工作稿", exact: true })
      .click();
    await expect(
      page.getByRole("textbox", { name: "剧本工作稿 · 改过的" }),
    ).toHaveValue(/旗绳轻碰木杆/u);
  } finally {
    await expect(await page.request.delete(api)).toBeOK();
  }
});
