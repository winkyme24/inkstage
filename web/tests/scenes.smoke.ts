import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const labels = {
  en: {
    nav: "Writing",
    add: "+ New scene",
    name: "Scene title",
    create: "Create and plan",
    position: "Position",
    notes: "Notes for this scene",
    more: "More about this scene",
    reveal: "What this scene reveals",
    rename: "Rename scene",
    involved: "Involved cards",
    readingOrder: "Reading order",
    save: "Save",
    reorder: "Reorder",
    up: "Move “铜锁背面” up",
    done: "Done",
    settings: "Writing settings",
    addSample: "+ Add style sample",
    sampleName: "Sample name",
    text: "Sample text",
    saveSettings: "Save settings",
  },
  "zh-CN": {
    nav: "正文",
    add: "+ 新建",
    name: "场名",
    create: "创建并备场",
    position: "位置",
    notes: "这一场的备注",
    more: "这一场的更多信息",
    reveal: "这一场揭开了什么",
    rename: "改场名",
    involved: "涉及",
    readingOrder: "阅读顺序",
    save: "保存",
    reorder: "调整顺序",
    up: "上移「铜锁背面」",
    done: "完成",
    settings: "写作设置",
    addSample: "+ 添加文字样本",
    sampleName: "样本名称",
    text: "样本",
    saveSettings: "保存设置",
  },
} as const;

async function screenshot(page: Page, name: string) {
  const folder = process.env.INKSTAGE_SCENES_SCREENSHOTS;
  if (!folder) return;
  await mkdir(folder, { recursive: true });
  await page.screenshot({ path: join(folder, name + ".png") });
}

function gate() {
  let open!: () => void;
  const ready = new Promise<void>((resolve) => {
    open = resolve;
  });
  return { ready, open };
}

test.afterEach(async ({ page }) => {
  await page.request.patch("/api/me", { data: { locale: "en" } });
});

for (const locale of ["en", "zh-CN"] as const) {
  test(`plans scenes and saves writing settings in ${locale}`, async ({
    page,
  }) => {
    test.setTimeout(120_000);
    const words = labels[locale];
    await page.setViewportSize({ width: 1366, height: 768 });
    const email = process.env.INKSTAGE_SMOKE_EMAIL;
    const password = process.env.INKSTAGE_SMOKE_PASSWORD;
    await expect(
      await page.request.post("/api/auth/login", { data: { email, password } }),
    ).toBeOK();
    await expect(
      await page.request.patch("/api/me", { data: { locale } }),
    ).toBeOK();
    const created = await page.request.post("/api/projects", {
      data: { name: "潮汐钟", writing_language: "zh-CN" },
    });
    await expect(created).toBeOK();
    const project =
      (await created.json()) as components["schemas"]["ProjectOutput"];
    const projectApi = `/api/projects/${project.id}`;
    const anchor = await page.request.post(`${projectApi}/outline/nodes`, {
      data: { title: "守钟人找到了铜钥匙" },
    });
    await expect(anchor).toBeOK();
    const node = (await anchor.json()) as components["schemas"]["NodeDetail"];
    const person = await page.request.post(`${projectApi}/entities`, {
      data: {
        kind: "character",
        name: "阿芜",
        data: { true_self: { identity: "曾替守钟人送信。" } },
      },
    });
    await expect(person).toBeOK();
    const character =
      (await person.json()) as components["schemas"]["EntityOutput"];
    const first = await page.request.post(`${projectApi}/scenes`, {
      data: {
        title: "钟楼上的风",
        placement: { placed: true },
        cast: [{ character_id: character.id }],
        outline_node_ids: [node.id],
        brief: {
          notes: "阿芜踩着松动的石阶上楼。让读者先听到风，再听见潮汐钟。",
        },
      },
    });
    await expect(first).toBeOK();
    const planned =
      (await first.json()) as components["schemas"]["SceneDetail"];
    for (const [index, title] of [
      "石阶上的记号",
      "返潮时的船票",
      "守钟人的午饭",
      "棚门外的秧苗",
      "晒在窗边的纸",
      "木匣里的地图",
    ].entries()) {
      const extra = await page.request.post(`${projectApi}/scenes`, {
        data: { title, placement: { placed: index < 3 } },
      });
      await expect(extra).toBeOK();
      if (index === 1 || index === 2) {
        const row =
          (await extra.json()) as components["schemas"]["SceneDetail"];
        const url = `${projectApi}/scenes/${row.id}`;
        await expect(
          await page.request.put(url + "/draft", {
            data: { revision: 0, text: "涨潮以后，木船靠在旧桩上。" },
          }),
        ).toBeOK();
        if (index === 2)
          await expect(
            await page.request.put(url + "/chosen", {
              data: { draft_revision: 1 },
            }),
          ).toBeOK();
      }
    }
    await page.goto(`/p/${project.id}`);
    await page.getByRole("link", { name: words.nav, exact: true }).click();
    const heading = page.getByRole("heading", { name: planned.title });
    const frame = page.locator('[data-layout="scenes"]');
    const sidebar = frame.locator("aside").first();
    const involved = page.getByRole("complementary", { name: words.involved });
    const notes = page.getByLabel(words.notes);
    await expect(heading).toBeVisible();
    await expect(
      heading.locator("..").getByRole("button", { name: words.rename }),
    ).toBeVisible();
    await expect(sidebar).toHaveCSS("width", "301px");
    await expect(involved).toHaveCSS("width", "280px");
    await expect(notes).toHaveCSS("font-size", "21px");
    await screenshot(page, `${locale}-01-plan`);
    await notes.fill(
      [
        "风透过塔楼的百叶窗，扫掉石阶上积了一夜的花粉。",
        "阿芜先听见潮声。她扶着扶手，等最后一阵风过去才往上走。",
        "守钟人不在。小窗下面搁着一盏冷灯，灯盏旁边有一张折过三次的纸。",
        "先写她看见灯盏里干涸的油，再写她认出了纸边的手印。",
        "等钟声过去，她把纸路标放回原处，沿着向海的一侧离开。",
        "这里可以留一点空白。下一场从湖心的渡船开始。",
      ].join("\n"),
    );
    await page.setViewportSize({ width: 1920, height: 1080 });
    await expect(sidebar).toHaveCSS("width", "345px");
    await expect(involved).toHaveCSS("width", "335px");
    await expect(notes).toHaveCSS("font-size", "25px");
    await expect(notes).toHaveCSS("width", "850px");
    await screenshot(page, `${locale}-08-long-notes-1920`);

    await page.setViewportSize({ width: 1050, height: 768 });
    await expect(sidebar).toHaveCSS("width", "260px");
    await expect(involved).toBeHidden();
    const involvedToggle = page.getByRole("button", { name: words.involved });
    await expect(involvedToggle).toHaveAttribute("aria-expanded", "false");
    await screenshot(page, `${locale}-09-long-notes-1050`);
    await involvedToggle.focus();
    await involvedToggle.press("Enter");
    const involvedDialog = page.getByRole("dialog", { name: words.involved });
    await expect(involvedDialog).toBeVisible();
    await screenshot(page, `${locale}-11-involved-dialog-1050`);
    await page.keyboard.press("Escape");
    await expect(involvedDialog).toBeHidden();
    await expect(involved).toBeHidden();
    await expect(involvedToggle).toBeFocused();

    await page.setViewportSize({ width: 940, height: 768 });
    const reading = page.getByRole("button", {
      name: words.readingOrder,
      exact: true,
    });
    await expect(reading).toHaveAttribute("aria-expanded", "false");
    await reading.press("Enter");
    await expect(
      sidebar.getByRole("button", { name: planned.title }),
    ).toBeVisible();
    await reading.press("Enter");
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.getByText(words.more, { exact: true }).click();
    await expect(involved).toBeHidden();
    await expect(
      sidebar.getByRole("button", { name: planned.title }),
    ).toBeInViewport();
    await expect(page.getByRole("link", { name: node.title })).toHaveAttribute(
      "href",
      `/p/${project.id}?node=${node.id}`,
    );
    await page.getByLabel(words.reveal).fill("阿芜知道钥匙属于守钟人。");
    await page
      .getByLabel(words.notes)
      .fill("先写阿芜听到的风声，再写她认出铜钥匙。");
    const patch = page.waitForResponse(
      (response) =>
        response.request().method() === "PATCH" &&
        new URL(response.url()).pathname ===
          `${projectApi}/scenes/${planned.id}`,
    );
    const save = page.getByRole("button", { name: words.save, exact: true });
    await page.getByLabel(words.reveal).scrollIntoViewIfNeeded();
    await screenshot(page, `${locale}-10-expanded-plan-1366`);
    const reveal = await page.getByLabel(words.reveal).boundingBox();
    const saveBox = await save.boundingBox();
    expect(saveBox?.y).toBeGreaterThan(
      (reveal?.y ?? 0) + (reveal?.height ?? 0),
    );
    await save.click();
    expect((await patch).ok()).toBe(true);
    await screenshot(page, `${locale}-02-details`);

    await page.getByRole("button", { name: words.add, exact: true }).click();
    const form = page.getByRole("dialog");
    const title = form.getByRole("textbox", { name: words.name });
    await expect(title).toBeFocused();
    await title.fill("钥匙留下的印子");
    await form.getByRole("combobox", { name: words.position }).selectOption({
      label:
        locale === "en" ? "Before “石阶上的记号”" : "在「石阶上的记号」前面",
    });
    await screenshot(page, `${locale}-03-create`);
    const pendingDetail = gate();
    const releaseDetail = gate();
    const detailFinished = gate();
    let heldDetail = false;
    const sceneDetailPath = `**${projectApi}/scenes/*`;
    await page.route(sceneDetailPath, async (route) => {
      if (route.request().method() !== "GET" || heldDetail) {
        await route.continue();
        return;
      }
      const response = await route.fetch();
      const detail =
        (await response.json()) as components["schemas"]["SceneDetail"];
      const beforeRename = detail.title === "钥匙留下的印子";
      if (beforeRename) {
        heldDetail = true;
        pendingDetail.open();
        await releaseDetail.ready;
      }
      try {
        await route.fulfill({ response });
      } finally {
        if (beforeRename) detailFinished.open();
      }
    });
    await title.press("Enter");
    await expect(
      page.getByRole("heading", { name: "钥匙留下的印子" }),
    ).toBeVisible();
    try {
      await pendingDetail.ready;
      await page.getByRole("button", { name: words.rename }).click();
      const rename = page
        .getByRole("dialog")
        .getByRole("textbox", { name: words.name });
      await rename.fill("铜锁背面");
      await rename.press("Enter");
      await expect(
        page.getByRole("heading", { name: "铜锁背面" }),
      ).toBeVisible();
    } finally {
      releaseDetail.open();
    }
    await detailFinished.ready;
    await page.unroute(sceneDetailPath);
    await page.evaluate(
      () =>
        new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)),
        ),
    );
    await expect(page.getByRole("heading", { name: "铜锁背面" })).toBeVisible();

    await page.getByRole("button", { name: words.reorder }).click();
    await page.getByRole("button", { name: words.up }).click();
    await expect(page.getByRole("table").getByRole("row").nth(1)).toContainText(
      "铜锁背面",
    );
    await screenshot(page, `${locale}-04-order`);
    await page.getByRole("button", { name: words.done }).click();
    await expect(page.getByRole("heading", { name: "铜锁背面" })).toBeVisible();

    await page.getByRole("link", { name: words.settings }).click();
    await page.getByRole("button", { name: words.addSample }).click();
    await page
      .getByRole("textbox", { name: words.sampleName, exact: true })
      .fill("钟声");
    await page
      .getByRole("textbox", { name: words.text, exact: true })
      .fill("风从窗缝钻进来，吹响挂在门边的小铜铃。");
    const put = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        new URL(response.url()).pathname === `${projectApi}/writing`,
    );
    await page.getByRole("button", { name: words.saveSettings }).click();
    expect((await put).ok()).toBe(true);
    await page.reload();
    await expect(
      page.getByRole("textbox", { name: words.sampleName, exact: true }),
    ).toHaveValue("钟声");
    await screenshot(page, `${locale}-05-writing-settings`);
  });
}
