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
    permanentErase: "Erase (cannot be undone)",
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
    permanentErase: "抹掉（不能恢复）",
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

test("keeps composing through failed refreshes and reopens on the latest save", async ({
  page,
}) => {
  const project = await setup(page, "en");
  const created = await page.request.post(`/api/projects/${project}/scenes`, {
    data: { title: "The bell tower" },
  });
  await expect(created).toBeOK();
  const scene = (await created.json()) as components["schemas"]["SceneDetail"];
  const api = `/api/projects/${project}/scenes/${scene.id}`;
  const detail = (url: URL) => url.pathname === api;
  const draftRequest = (url: URL) => url.pathname === api + "/draft";
  await page.goto(`/p/${project}/scenes/${scene.id}?view=write`);
  const prose = page.getByRole("textbox", { name: labels.en.draft });
  await expect(prose).toBeVisible();
  const editor = await prose.elementHandle();
  let failDraftRead = true;
  await page.route(draftRequest, async (route) => {
    if (route.request().method() === "GET" && failDraftRead)
      return route.abort("connectionreset");
    return route.continue();
  });
  await page.route(detail, async (route) => {
    if (route.request().method() === "GET")
      return route.abort("connectionreset");
    return route.continue();
  });

  const first = "钟响了。";
  await prose.fill(first);
  await prose.press("Control+s");
  await expect(
    page.getByRole("status").filter({ hasText: /\bSaved\b/u }),
  ).toBeVisible();
  await prose.dispatchEvent("compositionstart");
  await page.evaluate(() =>
    window.dispatchEvent(new Event("visibilitychange")),
  );
  await expect(page.getByText(/Could not refresh the scene/u)).toBeVisible();
  await expect(
    page.getByText(/Could not refresh the working draft/u),
  ).toBeVisible();
  expect(await editor!.evaluate((node) => node.isConnected)).toBe(true);
  const second = first + "远处的灯还亮着。";
  await prose.fill(second);
  await prose.dispatchEvent("compositionend");
  await prose.press("Control+s");
  await expect
    .poll(
      async () => (await (await page.request.get(api + "/draft")).json()).text,
    )
    .toBe(second);
  await expect(
    page.getByRole("status").filter({ hasText: /\bSaved\b/u }),
  ).toBeVisible();

  await page.getByRole("button", { name: labels.en.back }).click();
  await page.getByRole("button", { name: "Write", exact: true }).click();
  await expect(prose).toHaveValue(second);
  failDraftRead = false;
  const third = second + "河边有人经过。";
  await prose.fill(third);
  await prose.press("Control+s");
  await expect
    .poll(
      async () => (await (await page.request.get(api + "/draft")).json()).text,
    )
    .toBe(third);
  await expect(page.getByRole("dialog")).toBeHidden();
});

test("drops stale draft answers while saving a 30,000-character paste", async ({
  page,
  context,
}) => {
  test.setTimeout(120_000);
  const project = await setup(page, "en");
  const created = await page.request.post(`/api/projects/${project}/scenes`, {
    data: { title: "The wet street" },
  });
  await expect(created).toBeOK();
  const scene = (await created.json()) as components["schemas"]["SceneDetail"];
  const api = `/api/projects/${project}/scenes/${scene.id}/draft`;
  await page.goto(`/p/${project}/scenes/${scene.id}?view=write`);
  const prose = page.getByRole("textbox", { name: labels.en.draft });
  await expect(prose).toBeVisible();
  const old = await (await page.request.get(api)).json();
  let markWaiting = () => {};
  const waiting = new Promise<void>((resolve) => {
    markWaiting = resolve;
  });
  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(
    (url) => url.pathname === api,
    async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      markWaiting();
      await held;
      await route.fulfill({ json: old });
    },
  );
  await page.evaluate(() =>
    window.dispatchEvent(new Event("visibilitychange")),
  );
  await waiting;

  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const block = "入夜，雨水顺着瓦檐滴落。\n\n";
  const clean = block.repeat(Math.ceil(30_000 / block.length)).slice(0, 30_000);
  await page.evaluate(
    (text) => navigator.clipboard.writeText(text),
    clean.replace("\n\n", "\v\f\x07"),
  );
  await prose.focus();
  await prose.press("Control+v");
  await expect(prose).toHaveValue(clean);
  await expect(
    page.getByText(/pasted text contained control characters/u),
  ).toBeVisible();
  await prose.press("Control+s");
  await expect(
    page.getByRole("status").filter({ hasText: /\bSaved\b/u }),
  ).toBeVisible();
  const delivered = page.waitForEvent(
    "requestfinished",
    (request) =>
      new URL(request.url()).pathname === api && request.method() === "GET",
  );
  release();
  await delivered;
  await page.evaluate(() => new Promise(requestAnimationFrame));
  await expect(prose).toHaveValue(clean);

  const replacement = "Street lamps\nThe rain stopped.";
  await page.evaluate(
    (text) => navigator.clipboard.writeText(text),
    replacement.replace("\n", "\v\x07"),
  );
  await prose.press("Control+a");
  await prose.press("Control+v");
  await expect(prose).toHaveValue(replacement);
  const readText = async () =>
    (await (await page.request.get(api)).json()).text;
  await prose.press("Control+s");
  await expect.poll(readText).toBe(replacement);
  await expect(
    page.getByRole("status").filter({ hasText: /\bSaved\b/u }),
  ).toBeVisible();
  await prose.press("Control+z");
  await expect(prose).toHaveValue(clean);
  await prose.press("Control+s");
  await expect.poll(readText).toBe(clean);
});

test("measures native typing and IME on a growing 30,000-character sheet", async ({
  page,
  context,
}) => {
  test.setTimeout(180_000);
  const project = await setup(page, "zh-CN");
  const api = `/api/projects/${project}/scenes`;
  const scene = await page.request.post(api, { data: { title: "钟声到门外" } });
  await expect(scene).toBeOK();
  const { id } = (await scene.json()) as components["schemas"]["SceneDetail"];
  const passage = "入夜，雨水顺着瓦檐滴落。\n\n";
  const full = passage
    .repeat(Math.ceil(30_000 / passage.length))
    .slice(0, 30_000);
  await expect(
    await page.request.put(`${api}/${id}/draft`, {
      data: { revision: 0, text: full },
    }),
  ).toBeOK();
  await page.goto(`/p/${project}/scenes/${id}?view=write`);
  const prose = page.getByRole("textbox", { name: labels["zh-CN"].draft });
  await expect(prose).toHaveValue(full);
  await prose.focus();
  const cdp = await context.newCDPSession(page);
  try {
    await prose.evaluate((element) => {
      const node = element as HTMLTextAreaElement & {
        times: number[];
        composingTimes: number[];
      };
      node.times = [];
      node.composingTimes = [];
      // Observe native input without replacing the value or forcing layout in its handler.
      node.addEventListener("input", (event) => {
        if (!(event instanceof InputEvent) || !event.isTrusted) return;
        const times = event.isComposing ? node.composingTimes : node.times;
        requestAnimationFrame(() => {
          node.getBoundingClientRect();
          times.push(performance.now() - event.timeStamp);
        });
      });
    });
    async function selectLast() {
      await prose.evaluate(async (element) => {
        const area = element as HTMLTextAreaElement;
        area.setSelectionRange(area.value.length - 1, area.value.length);
        await new Promise(requestAnimationFrame);
      });
    }
    for (let index = 0; index < 20; index += 1) {
      await selectLast();
      await page.keyboard.insertText(index % 2 ? "雨" : "风");
    }
    for (let index = 0; index < 10; index += 1) {
      await selectLast();
      await cdp.send("Input.imeSetComposition", {
        text: "yu",
        selectionStart: 2,
        selectionEnd: 2,
      });
      await page.evaluate(() => new Promise(requestAnimationFrame));
      await cdp.send("Input.imeSetComposition", {
        text: "雨",
        selectionStart: 1,
        selectionEnd: 1,
      });
      await page.evaluate(() => new Promise(requestAnimationFrame));
      await cdp.send("Input.insertText", { text: "雾" });
    }
    await expect(prose).toHaveValue(full.slice(0, -1) + "雾");
    const results = await prose.evaluate(async (element) => {
      await new Promise(requestAnimationFrame);
      const area = element as HTMLTextAreaElement & {
        times: number[];
        composingTimes: number[];
      };
      return {
        ordinary: area.times.slice(0, 20),
        composition: area.composingTimes,
        height: area.getBoundingClientRect().height,
      };
    });
    expect(results.ordinary).toHaveLength(20);
    expect(results.composition.length).toBeGreaterThanOrEqual(20);
    expect(results.height).toBeGreaterThan(768);
    await expect
      .poll(
        async () =>
          (await (await page.request.get(`${api}/${id}/draft`)).json()).text,
      )
      .toBe(full.slice(0, -1) + "雾");
    const timing = (samples: number[]) =>
      `mean ${(samples.reduce((sum, sample) => sum + sample, 0) / samples.length).toFixed(1)} ms, max ${Math.max(...samples).toFixed(1)} ms`;
    console.log(
      `30,000 characters, native input to the first frame: typing ${timing(results.ordinary)}; composition ${timing(results.composition)}.`,
    );
  } finally {
    await cdp.detach();
  }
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
      const write = page.getByRole("button", { name: words.write });
      await expect(write).toBeVisible();
      await capture(page, locale + "-06-outline-entry");
      await write.click();
      const draft = page.getByRole("textbox", { name: words.draft });
      const first =
        "井边的风转暖了。陆芒把陶盆移进门廊，给路过的人留出半步。\n\n她把铜勺倒扣在台阶上，等它干透。";
      await draft.fill(first);
      await expect(page.getByText(words.earlierDraft)).toBeHidden();
      await capture(page, locale + "-01-working-draft");
      await confirm(page, words.save);
      await page
        .getByRole("button", { name: words.choose, exact: true })
        .click();
      const choice = page.getByRole("dialog");
      await expect(choice).toContainText("水井边的花盆");
      await capture(page, locale + "-07-choose-confirmation");
      await choice
        .getByRole("button", { name: words.choose, exact: true })
        .click();
      await expect(choice).toBeHidden();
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
      await page
        .getByRole("table", { name: words.trash })
        .getByRole("button", { name: words.restore, exact: true })
        .click();
      const restore = page.getByRole("dialog");
      await capture(page, locale + "-08-restore");
      await restore
        .getByRole("button", { name: words.restore, exact: true })
        .click();
      await expect(restore).toBeHidden();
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
        .getByRole("button", { name: words.permanentErase, exact: true })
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

test("aligns the rules and keeps the full manuscript sheet editable", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const project = await setup(page, "zh-CN");
  const created = await page.request.post(`/api/projects/${project}/scenes`, {
    data: { title: "修钟的人" },
  });
  await expect(created).toBeOK();
  const scene = (await created.json()) as components["schemas"]["SceneDetail"];
  await page.goto(`/p/${project}/scenes/${scene.id}?view=write`);
  const draft = page.getByRole("textbox", { name: "工作稿" });
  const short = "钟楼里响了一声，推门的人收住了脚步。";
  const viewports = [
    [1366, 768, 714],
    [1920, 1080, 850],
  ] as const;
  for (const [name, text] of [
    ["empty", ""],
    ["short", short],
  ] as const) {
    if (text) await draft.fill(text);
    for (const [width, height] of viewports) {
      await page.setViewportSize({ width, height });
      const sheet = await draft.evaluate((node) => {
        if (!(node instanceof HTMLTextAreaElement)) throw new Error("No draft");
        node.blur();
        const growth = node.parentElement!;
        const paper = growth.parentElement!;
        const view = paper.parentElement!.getBoundingClientRect();
        const box = paper.getBoundingClientRect();
        const fieldStyle = getComputedStyle(node);
        const shellStyle = getComputedStyle(growth);
        const background = fieldStyle.backgroundImage;
        const stops = Array.from(background.matchAll(/([\d.]+)px/g), (match) =>
          Number(match[1]),
        );
        return {
          x: box.left + 12,
          y: view.bottom - 8,
          backgrounds: [shellStyle.backgroundImage, background],
          period: stops.at(-1),
          leading: Number.parseFloat(fieldStyle.lineHeight),
          shellLeading: Number.parseFloat(shellStyle.lineHeight),
          fonts: [shellStyle.fontSize, fieldStyle.fontSize],
        };
      });
      expect(sheet.backgrounds[0]).toBe("none");
      expect(sheet.backgrounds[1]).toMatch(/^repeating-linear-gradient\(/u);
      expect(sheet.period).toBeCloseTo(sheet.leading, 1);
      expect(sheet.shellLeading).toBe(sheet.leading);
      expect(sheet.fonts[0]).toBe(sheet.fonts[1]);
      await page.mouse.click(sheet.x, sheet.y);
      await expect(draft).toBeFocused();
      expect(
        await draft.evaluate((node: HTMLTextAreaElement) => [
          node.selectionStart,
          node.selectionEnd,
        ]),
      ).toEqual([text.length, text.length]);
      await draft.evaluate((node: HTMLTextAreaElement) => node.blur());
      await capture(page, `zh-CN-11-${name}-draft-${width}`);
    }
  }
  await confirm(page, labels["zh-CN"].choose);
  const passages = [
    "钟楼里的光刚好照进小窗，桌上的弹簧便亮了起来。她把两只螺丝按长短排在布上，继续拧那颗被油泥遮住的。楼梯下有人敲了两下铜栏，说门口放了一篮梨。",
    "她记得这座钟第一次停下的那个冬天。那时上楼的人都带灯，照见的只有墙皮和同伴的鞋底。后来窗玻璃换了新的，太阳一出来，连表盘背面那些旧划痕都能数清。",
    "匣子在桌边轻轻响了一下，齿轮已经转过半圈。街上卖饼的人拉开篷子，巷口的狗开始跟着推车跑。她停手听了许久，等响声落到心里，才继续把下一根簧片往上抬。",
    "楼下的孩子问她什么时候能听到报时。她说要等阴影走到石阶旁边，再试一次。孩子把剩下的梨放在窗台上，扑扑袖子走了，像是真打算去看那块不肯挪动的阴影。",
    "她用白布擦了一遍钟锤，没有擦掉背面的铅笔印。那是师傅留下给她的记号，一横一竖，提醒她哪一边先入槽。街边的人说这是新钟，只有她知道这些铜件已经陪过多少个冬天。",
    "忽然有风穿过木窗，桌角那页纸就翻了过去。纸背记着前一次修理的日子，下面是鞋匠画的一只小鸟。她伸手把纸压好，才发现窗外真的停着一只鸟，正侧头看她。",
  ];
  const finalLine = "她合上钟匣，听见桥那边也有人轻轻应了一声。";
  const changed = [
    ...passages,
    ...passages,
    ...passages,
    ...passages,
    ...passages,
    finalLine,
  ].join("\n\n");
  expect(changed.length).toBeGreaterThan(2_000);
  await draft.fill(changed);
  await draft.press("Control+s");
  await expect(page.getByText(/工作稿与选定正文不同，导出用第/u)).toBeVisible();

  for (const [width, height, measure] of viewports) {
    await page.setViewportSize({ width, height });
    await draft.press("Control+Home");
    const dimensions = await draft.evaluate((node) => {
      const rect = node.getBoundingClientRect();
      return {
        width: rect.width,
        height: rect.height,
        scrollHeight: node.scrollHeight,
      };
    });
    expect(dimensions.width).toBeCloseTo(measure, 0);
    expect(
      Math.abs(dimensions.height - dimensions.scrollHeight),
    ).toBeLessThanOrEqual(2);
    await capture(page, `zh-CN-09-long-draft-${width}-top`);
    await draft.press("Control+End");
    expect(
      await draft.evaluate((node) =>
        node instanceof HTMLTextAreaElement ? node.selectionStart : null,
      ),
    ).toBe(changed.length);
    expect(await draft.evaluate((node) => node.scrollTop)).toBe(0);
    await page.mouse.move(width / 2, height / 2);
    await page.mouse.wheel(0, height);
    await expect
      .poll(() => draft.evaluate((node) => node.getBoundingClientRect().bottom))
      .toBeLessThanOrEqual(height + 1);
    await expect(draft).toHaveValue(changed);
    await capture(page, `zh-CN-10-long-draft-${width}-last-line`);
  }
});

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
