import { expect } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";
import { mkdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const labels = {
  en: {
    draft: "Working draft",
    save: "Save as a version",
    choose: "Choose the working draft",
    back: "Back to plan",
    history: "Version history",
    write: "Write this",
    review: "Review Markdown export",
    download: "Download Markdown",
    delete: "Delete scene",
    trash: "Recently deleted scenes",
    restore: "Restore",
    erase: "Erase scene",
    mine: "Use this window’s draft",
    other: "Use the other window’s draft",
    earlierDraft: "Unsaved text from an earlier window",
    max: /up to 30,000 characters/u,
  },
  "zh-CN": {
    draft: "工作稿",
    save: "存为一版",
    choose: "选定工作稿",
    back: "回到备场",
    history: "历史版本",
    write: "写这一场",
    review: "导出前核对",
    download: "下载 Markdown",
    delete: "删除这一场",
    trash: "最近删除的场",
    restore: "放回",
    erase: "抹掉整场",
    mine: "用这个窗口的稿",
    other: "用另一个窗口的稿",
    earlierDraft: "其他窗口留有未保存的文字",
    max: /最多能保存 30,000 个字符/u,
  },
} as const;

async function capture(page: Page, name: string) {
  const dir = process.env.INKSTAGE_PROSE_SCREENSHOTS;
  if (!dir) return;
  await mkdir(dir, { recursive: true });
  await page.screenshot({ path: join(dir, name + ".png") });
}

async function setup(page: Page, locale: keyof typeof labels) {
  await page.setViewportSize({ width: 1366, height: 768 });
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
  const result = await page.request.post("/api/projects", {
    data: { name: "风从井口来", writing_language: "zh-CN" },
  });
  await expect(result).toBeOK();
  return ((await result.json()) as components["schemas"]["ProjectOutput"]).id;
}

async function confirm(
  page: Page,
  label: string,
  scope: Page | Locator = page,
) {
  await scope.getByRole("button", { name: label, exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: label, exact: true }).click();
  await expect(dialog).toBeHidden();
}

test.afterEach(async ({ page }) => {
  await page.request.patch("/api/me", { data: { locale: "en" } });
});

for (const locale of ["en", "zh-CN"] as const) {
  test(
    "writes, archives, exports and restores a scene in " + locale,
    async ({ page }) => {
      test.setTimeout(120_000);
      const words = labels[locale];
      const project = await setup(page, locale);
      const api = `/api/projects/${project}`;
      const result = await page.request.post(api + "/outline/nodes", {
        data: { title: "水井边的花盆" },
      });
      await expect(result).toBeOK();
      const node = (await result.json()) as components["schemas"]["NodeDetail"];
      await page.goto(`/p/${project}?node=${node.id}`);
      await page.getByRole("button", { name: words.write }).click();
      const draft = page.getByRole("textbox", { name: words.draft });
      const first =
        "井边的风转暖了。陆芒把陶盆移进门廊，给路过的人留出半步。\n\n她把铜勺倒扣在台阶上，等它干透。";
      await draft.fill(first);
      await expect(page.getByText(words.earlierDraft)).toBeHidden();
      await capture(page, locale + "-01-working-draft");
      await confirm(page, words.save);
      await confirm(page, words.choose);
      const chosen = page.url();
      const updated = first + "\n\n门外有人停了一会儿，才把手收回去。";
      await draft.fill(updated);
      await draft.press("Control+s");
      await expect
        .poll(async () => {
          const scenes = await page.request.get(api + "/scenes");
          const [scene] =
            (await scenes.json()) as components["schemas"]["SceneSummary"][];
          return scene?.draft_differs;
        })
        .toBe(true);
      await page.getByRole("button", { name: words.history }).click();
      await expect(
        page.getByRole("table", { name: words.history }),
      ).toBeVisible();
      await capture(page, locale + "-02-version-history");
      await page.getByRole("button", { name: words.back }).click();
      await page.getByRole("button", { name: words.review }).click();
      await expect(page.getByRole("dialog").getByRole("table")).toBeVisible();
      await capture(page, locale + "-03-export-report");
      const download = page.waitForEvent("download");
      await page.getByRole("button", { name: words.download }).click();
      const file = await (await download).path();
      expect(file).toBeTruthy();
      const text = await readFile(file!, "utf8");
      expect(text).toContain("井边的风转暖了。");
      expect(text).not.toContain("门外有人停了一会儿");
      await page.keyboard.press("Escape");
      await confirm(page, words.delete);
      await page.getByRole("button", { name: words.trash }).click();
      await confirm(
        page,
        words.restore,
        page.getByRole("table", { name: words.trash }),
      );
      await page.goto(chosen);
      await expect(draft).toHaveValue(updated);
      await page.getByRole("button", { name: words.back }).click();
      await confirm(page, words.delete);
      await page.getByRole("button", { name: words.trash }).click();
      await page
        .getByRole("button", { name: words.erase, exact: true })
        .click();
      await capture(page, locale + "-04-erase-scene");
      await page
        .getByRole("dialog")
        .getByRole("button", { name: words.erase, exact: true })
        .click();
      await expect(page.getByRole("dialog")).toBeHidden();
    },
  );

  test(
    "archives both sides of a two-window conflict in " + locale,
    async ({ page, context }) => {
      test.setTimeout(120_000);
      const words = labels[locale];
      const project = await setup(page, locale);
      const result = await page.request.post(
        `/api/projects/${project}/scenes`,
        {
          data: { title: "窗缝里的信", placement: { placed: true } },
        },
      );
      await expect(result).toBeOK();
      const scene =
        (await result.json()) as components["schemas"]["SceneDetail"];
      const api = `/api/projects/${project}/scenes/${scene.id}`;
      const url = `/p/${project}/scenes/${scene.id}?view=write`;
      const otherPage = await context.newPage();
      try {
        await otherPage.setViewportSize({ width: 1366, height: 768 });
        await Promise.all([page.goto(url), otherPage.goto(url)]);
        const here = page.getByRole("textbox", { name: words.draft });
        const there = otherPage.getByRole("textbox", { name: words.draft });
        await expect(there).toBeVisible();
        const first =
          "一只青陶碗倒扣在窗台上。雨停以后，窗框拢着淡淡的水汽。\n\n她掀开碗沿，从底下摸出一张纸。墨迹已经洇开，只剩一个字还看得清。";
        const second =
          "信折成四折，放在陶碗下面。她等脚步声出了巷子，才从窗台上把碗挪开。\n\n纸背粘着一片干叶。她捏着叶柄，认出那是井边那棵树上的。";
        await there.fill(second);
        await here.fill(first);
        await here.press("Control+s");
        await expect
          .poll(
            async () =>
              (await (await page.request.get(api + "/draft")).json()).text,
          )
          .toBe(first);
        const conflict = otherPage.getByRole("dialog");
        if (!(await conflict.isVisible())) await there.press("Control+s");
        await expect(conflict.getByText(first, { exact: true })).toBeVisible();
        await expect(conflict.getByText(second, { exact: true })).toBeVisible();
        await capture(otherPage, locale + "-05-two-windows");
        const keep = locale === "en" ? words.other : words.mine;
        const winner = locale === "en" ? first : second;
        const loser = locale === "en" ? second : first;
        await conflict.getByRole("button", { name: keep }).click();
        await expect(conflict).toBeHidden();
        await expect(there).toHaveValue(winner);
        const versions = (await (
          await page.request.get(api + "/versions")
        ).json()) as components["schemas"]["VersionSummary"][];
        const archive = versions.find(
          ({ saved_as }) => saved_as === "conflict",
        );
        expect(archive).toBeTruthy();
        const stored = await page.request.get(api + "/versions/" + archive!.id);
        expect((await stored.json()).content.text).toBe(loser);
        await otherPage.reload();
        await expect(there).toHaveValue(winner);
        await context.grantPermissions(["clipboard-read", "clipboard-write"]);
        await otherPage.bringToFront();
        const exact = "木".repeat(30_000);
        await otherPage.evaluate(
          (text) => navigator.clipboard.writeText(text),
          exact,
        );
        await there.press("Control+a");
        await there.press("Control+v");
        await expect(there).toHaveValue(exact);
        await there.press("Control+s");
        await expect
          .poll(
            async () =>
              (
                (await (await page.request.get(api + "/draft")).json())
                  .text as string
              ).length,
          )
          .toBe(30_000);
        const over = exact + "月";
        await otherPage.evaluate(
          (text) => navigator.clipboard.writeText(text),
          over,
        );
        await there.press("Control+a");
        await there.press("Control+v");
        await expect(
          otherPage.getByRole("alert").filter({ hasText: words.max }),
        ).toBeVisible();
        await expect(there).toHaveValue(over);
        await expect(
          otherPage.getByRole("button", { name: words.choose }),
        ).toBeDisabled();
        await otherPage.reload();
        await expect(there).toHaveValue(over);
      } finally {
        await otherPage.close();
      }
    },
  );
}

test("keeps a failed or lost draft and resumes after the session ends", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const project = await setup(page, "en");
  const created = await page.request.post(`/api/projects/${project}/scenes`, {
    data: { title: "河港送来的纸箱" },
  });
  await expect(created).toBeOK();
  const scene = (await created.json()) as components["schemas"]["SceneDetail"];
  const draftApi = `/api/projects/${project}/scenes/${scene.id}/draft`;
  const url = `/p/${project}/scenes/${scene.id}?view=write`;
  await page.goto(url);
  const prose = page.getByRole("textbox", { name: "Working draft" });
  const written = "木桥湿着，行李箱还在门边。";
  let requests = 0;
  const pattern = "**" + draftApi;
  await page.route(pattern, async (route) => {
    if (route.request().method() !== "PUT") return route.continue();
    requests += 1;
    await route.fulfill({
      status: 422,
      json: {
        error: {
          code: "validation_failed",
          message: "Draft save refused.",
          params: {},
        },
      },
    });
  });
  await prose.dispatchEvent("compositionstart");
  await prose.fill(written);
  await prose.press("Control+s");
  expect(requests).toBe(0);
  await prose.dispatchEvent("compositionend");
  await prose.press("Control+s");
  await expect(
    page.getByText("Draft save refused.", { exact: false }),
  ).toBeVisible();
  await expect(prose).toHaveValue(written);
  await page.reload();
  await expect(prose).toHaveValue(written);
  await page.unroute(pattern);

  const longer = written + "远处有人摇了一下铃。";
  await page.route(pattern, async (route) => {
    if (route.request().method() !== "PUT") return route.continue();
    const committed = await route.fetch();
    expect(committed.ok()).toBe(true);
    await route.abort("connectionreset");
  });
  await prose.fill(longer);
  await prose.press("Control+s");
  await expect
    .poll(async () => (await (await page.request.get(draftApi)).json()).text)
    .toBe(longer);
  await page.reload();
  await expect(prose).toHaveValue(longer);
  await page.unroute(pattern);

  await expect(await page.request.post("/api/auth/logout")).toBeOK();
  const final = longer + "她没有回头。";
  await prose.fill(final);
  await prose.press("Control+s");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Email").fill(process.env.INKSTAGE_SMOKE_EMAIL!);
  await page.getByLabel("Password").fill(process.env.INKSTAGE_SMOKE_PASSWORD!);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(prose).toHaveValue(final);
  await prose.press("Control+s");
  await expect
    .poll(async () => (await (await page.request.get(draftApi)).json()).text)
    .toBe(final);
});
