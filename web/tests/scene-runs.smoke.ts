import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

type Schema = components["schemas"];

const words = {
  en: {
    approaches: "See approaches",
    preview: "Review what will be sent",
    send: "Send and start",
    confirmBudget: "Confirm and start",
    budget: "Confirm the scene budget",
    estimateUnknown: "The cost cannot yet be estimated.",
    selected: "Write 2 selected approaches",
    thinking: /Writing version \d of 2/u,
    draft: "Working draft",
    added: "Paragraph added to the working draft",
    take: /Add paragraph 1 from version \d to the working draft/iu,
    compare: "Compare versions",
    first: "First version",
  },
  "zh-CN": {
    approaches: "看写法",
    preview: "查看发送明细",
    send: "发送并开始",
    confirmBudget: "确认并开始",
    budget: "确认这一场的预算",
    estimateUnknown: "暂时无法估算费用。",
    selected: "写出勾选的 2 种写法",
    thinking: /正在写第 \d 版，共 2 版/u,
    draft: "工作稿",
    added: "已把这一段放进工作稿",
    take: /把第 \d 版第 1 段放进工作稿/u,
    compare: "比稿",
    first: "左边的版本",
  },
} as const;

async function capture(page: Page, name: string) {
  const directory = process.env.INKSTAGE_RUN_SCREENSHOTS;
  if (!directory) return;
  await mkdir(directory, { recursive: true });
  await page.screenshot({ path: join(directory, name + ".png") });
}

for (const locale of ["en", "zh-CN"] as const) {
  test(`previews, recovers and compares a paid scene run in ${locale}`, async ({
    page,
    context,
  }) => {
    test.setTimeout(120_000);
    const copy = words[locale];
    await page.setViewportSize({ width: 1366, height: 768 });
    const email = process.env.INKSTAGE_SMOKE_EMAIL;
    const password = process.env.INKSTAGE_SMOKE_PASSWORD;
    if (!email || !password)
      throw new Error("Smoke account was not configured.");
    await expect(
      await page.request.post("/api/auth/login", {
        data: {
          email: email.replace("@", `+scene-runs-${locale.toLowerCase()}@`),
          password,
        },
      }),
    ).toBeOK();
    await expect(
      await page.request.post("/api/auth/password", {
        data: {
          current_password: password,
          new_password: `${password}-scene-runs`,
        },
      }),
    ).toBeOK();
    await expect(
      await page.request.patch("/api/me", { data: { locale } }),
    ).toBeOK();
    const credential = await page.request.post("/api/me/credentials", {
      data: {
        provider: "anthropic",
        label: "Scene browser fixture",
        key: "invented-key",
        priority: 100,
        tier_models: { "text.fast": "sample", "text.strong": "sample" },
      } satisfies Schema["CredentialCreate"],
    });
    await expect(credential).toBeOK();
    const credentialId = (
      (await credential.json()) as Schema["CredentialOutput"]
    ).id;
    try {
      const project = await page.request.post("/api/projects", {
        data: { name: "雨后的钟楼", writing_language: "zh-CN" },
      });
      await expect(project).toBeOK();
      const id = ((await project.json()) as Schema["ProjectOutput"]).id;
      const api = `/api/projects/${id}`;
      const initial = await page.request.get(api + "/writing");
      await expect(initial).toBeOK();
      await expect(
        await page.request.put(api + "/writing", {
          data: { ...(await initial.json()), scene_budget_usd: "0" },
        }),
      ).toBeOK();
      const created = await page.request.post(api + "/scenes", {
        data: {
          title: "门外的雨",
          brief: { notes: "让人物从敲门声认出来客。" },
        },
      });
      await expect(created).toBeOK();
      const scene = (await created.json()) as Schema["SceneDetail"];
      const sceneApi = `${api}/scenes/${scene.id}`;
      const plan = `/p/${id}/scenes/${scene.id}`;
      const original = "井边的石板还湿着。";
      await expect(
        await page.request.put(sceneApi + "/draft", {
          data: { revision: 0, text: original },
        }),
      ).toBeOK();
      await page.goto(plan);
      await page
        .getByRole("button", { name: copy.approaches, exact: true })
        .click();
      await page
        .getByRole("dialog")
        .getByRole("button", { name: copy.preview })
        .click();
      let dialog = page.getByRole("dialog");
      await expect(
        dialog.getByText(copy.estimateUnknown).first(),
      ).toBeVisible();
      await capture(page, locale + "-01-preview");
      const runApi = `${api}/assist/runs`;
      const history = `${runApi}?scene_id=${scene.id}`;
      expect(await (await page.request.get(history)).json()).toEqual([]);
      await dialog.getByRole("button", { name: copy.send }).click();
      await expect(
        dialog.getByRole("heading", { name: copy.budget }),
      ).toBeVisible();
      await capture(page, locale + "-02-budget");
      await dialog.getByRole("button", { name: copy.confirmBudget }).click();
      await expect(
        page.getByRole("checkbox", { name: /先让院门开/u }),
      ).toBeVisible();
      await capture(page, locale + "-03-approaches");
      await page.getByRole("checkbox", { name: /先让院门开/u }).uncheck();
      await page.getByRole("button", { name: copy.selected }).click();
      dialog = page.getByRole("dialog");
      await dialog.getByRole("button", { name: copy.send }).click();
      await expect(
        dialog.getByRole("heading", { name: copy.budget }),
      ).toBeVisible();

      // Commit at the server while withholding the successful answer from this window.
      await page.route(
        (url) => url.pathname === runApi,
        async (route) => {
          if (route.request().method() !== "POST") return route.continue();
          const accepted = await route.fetch();
          expect(accepted.status()).toBe(202);
          await route.abort("connectionreset");
        },
      );
      await dialog.getByRole("button", { name: copy.confirmBudget }).click();
      await expect(page.getByText(copy.thinking)).toBeVisible({
        timeout: 15_000,
      });
      await capture(page, locale + "-04-arriving");
      await page.reload();
      const other = await context.newPage();
      try {
        await other.goto(plan + "?view=compare");
        await expect(
          other.getByRole("combobox", { name: copy.first }),
        ).toBeVisible({ timeout: 25_000 });
      } finally {
        await other.close();
      }
      const runs = (await (
        await page.request.get(history)
      ).json()) as Schema["RunListEntry"][];
      expect(runs.map(({ tool }) => tool)).toEqual([
        "scene_write",
        "scene_approaches",
      ]);
      const loadVersions = async () =>
        (await (
          await page.request.get(sceneApi + "/versions")
        ).json()) as Schema["VersionSummary"][];
      await expect
        .poll(async () => (await loadVersions()).length, { timeout: 25_000 })
        .toBe(2);
      const versions = await loadVersions();
      expect(versions.some(({ stop }) => stop === "max_tokens")).toBe(true);
      expect(
        versions.some(({ unknown_cost_calls }) => unknown_cost_calls === 1),
      ).toBe(true);
      expect(
        (await (await page.request.get(sceneApi + "/draft")).json()).text,
      ).toBe(original);
      await expect(
        page.getByRole("combobox", { name: copy.first }),
      ).toBeVisible();
      await expect(
        page.getByText("纽扣的来历由写手补出。").first(),
      ).toBeVisible();
      for (const [width, height] of [
        [1366, 768],
        [1920, 1080],
        [1050, 768],
      ] as const) {
        await page.setViewportSize({ width, height });
        await capture(page, locale + "-05-compare-" + width);
      }
      await page.setViewportSize({ width: 1366, height: 768 });
      await page.getByRole("button", { name: copy.take }).first().click();
      await expect(
        page.getByRole("status").filter({ hasText: copy.added }),
      ).toBeVisible();
      await capture(page, locale + "-06-mixed");
      const draft = page.getByRole("textbox", { name: copy.draft });
      await expect(draft).not.toHaveValue(original);
      await draft.press("Control+z");
      await expect(draft).toHaveValue(original);
      await draft.press("Control+s");
      await expect
        .poll(
          async () =>
            (await (await page.request.get(sceneApi + "/draft")).json()).text,
        )
        .toBe(original);
    } finally {
      await page.request.delete(`/api/me/credentials/${credentialId}`);
    }
  });
}
