import { mkdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";
import { openSmokeSession } from "./support/smoke-session";

type Schema = components["schemas"];

async function capture(page: Page, name: string) {
  const dir = process.env.INKSTAGE_REVIEW_SCREENSHOTS;
  if (!dir) return;
  await mkdir(dir, { recursive: true });
  await page.screenshot({ path: join(dir, name + ".png") });
}

test("reviews fixed versions from Compare and the scene tab, with export and erasure", async ({
  page,
}) => {
  test.setTimeout(180_000);
  page.setDefaultTimeout(12_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(await openSmokeSession(page)).toBeOK();
  await expect(
    await page.request.put("/api/local/settings/locale", {
      data: { locale: "zh-CN" },
    }),
  ).toBeOK();
  await expect(
    await page.request.post("/api/me/credentials", {
      data: {
        provider: "anthropic",
        label: "Review browser fixture",
        key: "invented-key",
        priority: 100,
        tier_models: { "text.strong": "sample" },
      } satisfies Schema["CredentialCreate"],
    }),
  ).toBeOK();
  const created = await page.request.post("/api/projects", {
    data: { name: "河岸来信", writing_language: "zh-CN" },
  });
  await expect(created).toBeOK();
  const project = ((await created.json()) as Schema["ProjectOutput"]).id;
  const api = `/api/projects/${project}`;
  const writing = await page.request.get(api + "/writing");
  await expect(writing).toBeOK();
  await expect(
    await page.request.put(api + "/writing", {
      data: { ...(await writing.json()), scene_budget_usd: "0" },
    }),
  ).toBeOK();
  const paths: string[] = [];
  page.on("request", (request) => paths.push(new URL(request.url()).pathname));

  async function makeScene(title: string, text: string, notes = "") {
    const response = await page.request.post(api + "/scenes", {
      data: { title, placement: { placed: true } },
    });
    await expect(response).toBeOK();
    const scene = (await response.json()) as Schema["SceneDetail"];
    const url = `${api}/scenes/${scene.id}`;
    if (notes)
      await expect(
        await page.request.patch(url, {
          data: { revision: scene.revision, brief: { ...scene.brief, notes } },
        }),
      ).toBeOK();
    const drafted = await page.request.put(url + "/draft", {
      data: { revision: 0, text },
    });
    await expect(drafted).toBeOK();
    return {
      url,
      path: `/p/${project}/scenes/${scene.id}`,
      draft: (await drafted.json()) as Schema["DraftResponse"],
    };
  }

  const earlier = await makeScene(
    "上游旧船",
    "桨".repeat(8200) + "\n最后一支油灯落地就碎了。",
  );
  await expect(
    await page.request.put(earlier.url + "/chosen", {
      data: { draft_revision: earlier.draft.revision },
    }),
  ).toBeOK();

  const prose = [
    "雨夜渡口，风贴着水吹。阿柳把伞收在渡棚边，往岸上望了一眼。",
    "她从包里摸出火石，点亮了最后一支油灯。灯光照见门边水淋淋的脚印。",
    "她沿石阶走过去，直接走向东侧的木箱，打开盖子，取出一把铜钥匙。",
    "她把钥匙收好，矮身让过一根缆绳。就在这时，第三艘船刚好靠岸。",
    "船工往岸上搭起一块跳板。她没有上去，只把信交到他手上。",
  ].join("\n\n");
  const scene = await makeScene("雨夜渡口", prose);
  await expect(
    await page.request.put(scene.url + "/chosen", {
      data: { draft_revision: scene.draft.revision },
    }),
  ).toBeOK();
  const versions = await page.request.get(scene.url + "/versions");
  await expect(versions).toBeOK();
  const [original] = (await versions.json()) as Schema["VersionSummary"][];
  const start = page.getByRole("button", { name: "开始审稿", exact: true });
  const dialog = page.getByRole("dialog");

  await page.goto(scene.path + "?view=compare");
  await page.getByRole("button", { name: "审这一版" }).first().click();
  await expect(page).toHaveURL(
    new RegExp(`view=review&version=${original!.id}`),
  );
  await expect(start).toBeEnabled();
  await expect(page.getByText("人物卡包含「藏起来的一面」。")).toBeVisible();
  await expect(page.getByText(/上游旧船 · 裁去开头/u)).toBeVisible();
  await capture(page, "01-start-1440x900");
  await start.click();
  await expect(page.getByRole("button", { name: "停止审稿" })).toBeVisible();
  await capture(page, "03-running-1440x900");
  await expect(page.getByRole("region", { name: "审稿意见" })).toBeVisible({
    timeout: 15_000,
  });
  const firstMark = page.getByRole("button", { name: /第 1 条意见/u });
  const firstCard = page.getByRole("button", { name: /前后矛盾 · 严重/u });
  await firstMark.focus();
  await firstMark.press("Enter");
  await expect(firstCard).toBeFocused();
  await firstCard.press("Enter");
  await expect(firstMark).toBeFocused();
  await capture(page, "04-findings-1440x900");
  await page.setViewportSize({ width: 1366, height: 768 });
  await capture(page, "04-findings-1366x768");
  await page.setViewportSize({ width: 1440, height: 900 });

  await page.getByRole("button", { name: "忽略", exact: true }).first().click();
  await page.getByRole("button", { name: "以后不再提这类" }).click();
  const ruleInput = dialog.getByRole("textbox");
  await expect(ruleInput).toHaveValue(/油灯已经摔碎/u);
  await ruleInput.fill("渡船上的油灯可以在下一场补充一次。");
  await dialog.getByRole("button", { name: "取消" }).click();
  await page.getByRole("button", { name: "以后不再提这类" }).click();
  await expect(ruleInput).toHaveValue("渡船上的油灯可以在下一场补充一次。");
  await dialog.getByRole("button", { name: "保存规则", exact: true }).click();
  await expect(dialog).toBeHidden();
  await page.getByRole("button", { name: "撤销", exact: true }).click();
  await expect(firstMark).toBeVisible();

  await page.getByRole("button", { name: "导出 Markdown" }).click();
  await expect(dialog.getByText(/油灯已经摔碎/u)).toBeVisible();
  await capture(page, "09-export-1440x900");
  const saved = page.waitForEvent("download");
  await dialog.getByRole("button", { name: "下载 Markdown" }).click();
  const download = await saved;
  expect(download.suggestedFilename()).toMatch(/\.md$/u);
  expect(await readFile(await download.path(), "utf8")).toContain(
    "点亮了最后一支油灯",
  );
  await dialog
    .getByRole("button", { name: "关闭", exact: true })
    .last()
    .click();

  await page.getByRole("button", { name: "带着这条意见改写" }).first().click();
  const instruction = dialog.getByRole("textbox", {
    name: "说明",
    exact: true,
  });
  await expect(instruction).toHaveValue(/点亮了最后一支油灯.*油灯已经摔碎/u);
  await instruction.fill("校样改写");
  await dialog.getByRole("button", { name: "查看发送明细" }).click();
  await dialog.getByRole("button", { name: "发送并开始" }).click();
  const budget = dialog.getByRole("button", { name: "确认并开始" });
  await budget.click();
  await expect(page).toHaveURL(/view=compare$/u);
  await expect
    .poll(async () => {
      const response = await page.request.get(scene.url + "/versions");
      return ((await response.json()) as Schema["VersionSummary"][]).length;
    })
    .toBeGreaterThan(1);
  const originalText = await page.request.get(
    scene.url + `/versions/${original!.id}`,
  );
  expect(
    ((await originalText.json()) as Schema["VersionDetail"]).content.text,
  ).toBe(prose);

  const long = await makeScene(
    "堤岸望灯",
    "等待审稿。\n\n" + "岸上的灯一盏接着一盏。\n".repeat(1100),
  );
  await page.goto(long.path);
  await page.getByRole("link", { name: "审稿", exact: true }).click();
  await expect(page.getByText(/一次最多审 30,000 字/u)).toBeVisible();
  await expect(start).toBeEnabled();
  await capture(page, "02-long-1440x900");
  await start.click();
  const stop = page.getByRole("button", { name: "停止审稿" });
  await expect(stop).toBeVisible();
  await page.reload();
  await expect(stop).toBeVisible();
  await stop.click();
  await expect(page.getByRole("heading", { name: "已停止" })).toBeVisible();

  const refused = await makeScene(
    "排练间",
    "空房间的门合上了。",
    "批注".repeat(2100),
  );
  await page.goto(refused.path + "?view=review");
  await expect(page.getByText(/备注超过上下文上限/u)).toBeVisible();
  await expect(start).toHaveCount(0);
  const refusedRuns = await page.request.get(refused.url + "/reviews");
  expect(((await refusedRuns.json()) as Schema["ReviewRunPage"]).items).toEqual(
    [],
  );

  const clean = await makeScene(
    "江面放晴",
    "天亮以后，阿柳解开船缆。船顺着缓流离岸。",
  );
  await page.goto(clean.path + "?view=review");
  await start.click();
  await expect(page.getByText("未发现逻辑问题", { exact: true })).toBeVisible();
  await capture(page, "05-clean-1440x900");

  const unusable = await makeScene(
    "夜半的桨声",
    "损坏回复。船工把桨靠在门口。",
  );
  await page.goto(unusable.path + "?view=review");
  await start.click();
  await expect(
    page.getByRole("heading", { name: "审稿结果无法使用" }),
  ).toBeVisible();
  await expect(page.getByText(/已知费用.*0\.00044/u)).toBeVisible();
  await expect(page.getByText(/不扣费|免费/u)).toHaveCount(0);
  await capture(page, "06-unusable-1440x900");

  await page.goto(scene.path + "?view=review");
  await page.getByRole("button", { name: "本场审稿记录" }).click();
  await expect(page.getByText("已完成，有 4 条意见")).toBeVisible();
  await capture(page, "07-history-1440x900");
  await page.getByRole("button", { name: "抹掉", exact: true }).click();
  await expect(dialog.getByRole("button", { name: "取消" })).toBeFocused();
  await capture(page, "08-erase-1440x900");
  await dialog.getByRole("button", { name: "抹掉", exact: true }).click();
  await page.getByRole("button", { name: "打开结果" }).click();
  await expect(page.getByText("内容已抹掉", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "受审正文" })).toHaveCount(0);
  expect(paths).not.toContain("/api/features");
});
