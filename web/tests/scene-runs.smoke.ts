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
    thinking: /Writing version 2 of 2/u,
    draft: "Working draft",
    added: "Paragraph added to the working draft",
    take: /Add paragraph 1 from version \d to the working draft/iu,
    compare: "Compare versions",
    version: "Version to read",
    choose: "Choose this version",
  },
  "zh-CN": {
    approaches: "看写法",
    preview: "查看发送明细",
    send: "发送并开始",
    confirmBudget: "确认并开始",
    budget: "确认这一场的预算",
    estimateUnknown: "暂时无法估算费用。",
    selected: "写出勾选的 2 种写法",
    thinking: /正在写第 2 版，共 2 版/u,
    draft: "工作稿",
    added: "已把这一段放进工作稿",
    take: /把第 \d 版第 1 段放进工作稿/u,
    compare: "比稿",
    version: "阅读版本",
    choose: "选定这一版",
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
    test.setTimeout(180_000);
    page.setDefaultTimeout(15_000);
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
      const budget = locale === "zh-CN" ? "0.0001" : "0";
      await expect(
        await page.request.put(api + "/writing", {
          data: { ...(await initial.json()), scene_budget_usd: budget },
        }),
      ).toBeOK();
      if (locale === "zh-CN") {
        const earlier = await page.request.post(api + "/scenes", {
          data: { title: "院外的脚步", placement: { placed: true } },
        });
        await expect(earlier).toBeOK();
        const earlierId = ((await earlier.json()) as Schema["SceneDetail"]).id;
        await expect(
          await page.request.put(`${api}/scenes/${earlierId}/draft`, {
            data: {
              revision: 0,
              text: "井边响起脚步，灯被晚风吹斜。\n\n".repeat(800),
            },
          }),
        ).toBeOK();
        await expect(
          await page.request.put(`${api}/scenes/${earlierId}/chosen`, {
            data: { draft_revision: 1 },
          }),
        ).toBeOK();
      }
      const created = await page.request.post(api + "/scenes", {
        data: {
          title: "门外的雨",
          brief: { notes: "让人物从敲门声认出来客。" },
          placement: { placed: true },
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
      await expect(
        dialog.getByRole("button", { name: copy.send }),
      ).toBeInViewport({ ratio: 1 });
      await capture(page, locale + "-01-preview");
      if (locale === "zh-CN") {
        const standardSummary = dialog.getByText(
          /够用共用 9362 字，第 1 次调用另带 \d+ 字/u,
        );
        await expect(standardSummary).toHaveCSS("font-size", "14px");
        await expect(
          dialog.getByText(
            "前文「院外的脚步」截短 1 处，多给一些共用 15824 字。",
          ),
        ).toBeVisible();
        await dialog.getByRole("radio", { name: /多给一些/u }).check();
        await expect(
          dialog.getByText(/多给一些共用 15824 字，第 1 次调用另带 \d+ 字/u),
        ).toBeVisible();
        await dialog.getByRole("radio", { name: /够用/u }).check();
        const table = dialog.getByRole("table");
        const cut = table.getByText(/截短 [1-9]/u);
        await cut.scrollIntoViewIfNeeded();
        await expect(cut).toBeInViewport({ ratio: 1 });
        await capture(page, "zh-CN-07-cut-context");
      }
      const runApi = `${api}/assist/runs`;
      const history = `${runApi}?scene_id=${scene.id}`;
      expect(await (await page.request.get(history)).json()).toEqual([]);
      await dialog.getByRole("button", { name: copy.send }).click();
      if (locale === "en") {
        await expect(
          dialog.getByRole("heading", { name: copy.budget }),
        ).toBeVisible();
        await expect(dialog.getByText(/Ask before each run/u)).toBeVisible();
        await capture(page, locale + "-02-budget");
        await dialog.getByRole("button", { name: copy.confirmBudget }).click();
      }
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
      const confirm = dialog.getByRole("button", {
        name:
          locale === "zh-CN"
            ? /仅本场提高到 0\.00054 美元并开始/u
            : copy.confirmBudget,
      });
      await expect(confirm).toBeVisible();
      if (locale === "zh-CN") {
        const budgetRule = dialog.getByText(/本次费用可能超过新额度/u);
        await expect(budgetRule).toHaveCSS("font-size", "14px");
        await expect(budgetRule).toBeInViewport({ ratio: 1 });
        for (const value of ["0.00044 美元", "0.0001 美元", "0.00054 美元"])
          await expect(
            dialog.locator("dd").getByText(value, { exact: true }),
          ).toBeVisible();
        await capture(page, "zh-CN-02-raised-budget");
      }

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
      await confirm.click();
      await expect(page.getByText(copy.thinking)).toBeVisible({
        timeout: 15_000,
      });
      await expect(
        page
          .getByRole("article")
          .getByText(
            locale === "zh-CN"
              ? /截至目前已知费用.*进行中 1 次，费用待结算/u
              : /Known cost so far.*1 call in progress, cost pending/u,
          ),
      ).toBeVisible();
      await expect(
        page
          .getByRole("article")
          .getByText(
            locale === "zh-CN" ? /1 次费用未知/u : /1 call with unknown cost/u,
          ),
      ).toBeHidden();
      await expect(
        page.getByRole("button", {
          name:
            locale === "zh-CN" ? "再查一次运行记录" : "Check for the run again",
        }),
      ).toBeHidden();
      await expect(page.getByText(/细雨落在院里/u)).toBeVisible();
      await expect(page.getByText(/屋角的灯还亮着/u)).toBeVisible();
      await expect(
        page.getByRole("button", { name: copy.choose, exact: true }),
      ).toBeInViewport({ ratio: 1 });
      await capture(page, locale + "-04-second-version-arriving");
      await page.unrouteAll({ behavior: "wait" });
      await page.reload();
      const other = await context.newPage();
      try {
        await other.goto(plan + "?view=compare");
        await expect(
          other.getByRole("combobox", { name: copy.version }).first(),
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
        page.getByRole("combobox", { name: copy.version }),
      ).toHaveCount(2);
      await expect(
        page.getByText("纽扣的来历由写手补出。").first(),
      ).toBeVisible();
      for (const [width, height] of [
        [1366, 768],
        [1920, 1080],
        [1050, 768],
      ] as const) {
        await page.setViewportSize({ width, height });
        const action = page
          .getByRole("button", { name: copy.choose, exact: true })
          .first();
        await expect(action).toBeInViewport({ ratio: 1 });
        await capture(page, locale + "-05-compare-" + width);
      }
      await page.setViewportSize({ width: 1366, height: 768 });
      const isDraftWrite = (url: URL) => url.pathname === sceneApi + "/draft";
      let releaseDraftWrite = () => {};
      const heldDraftWrite = new Promise<void>((resolve) => {
        releaseDraftWrite = resolve;
      });
      let intercepted = false;
      await page.route(isDraftWrite, async (route) => {
        if (route.request().method() !== "PUT" || intercepted)
          return route.continue();
        intercepted = true;
        const response = await route.fetch();
        await heldDraftWrite;
        await route.fulfill({ response });
      });
      const firstWrite = page.waitForRequest(
        (request) =>
          request.method() === "PUT" && isDraftWrite(new URL(request.url())),
      );
      await page.getByRole("button", { name: copy.take }).first().click();
      await expect(
        page.getByRole("status").filter({ hasText: copy.added }),
      ).toBeVisible();
      await capture(page, locale + "-06-mixed");
      const draft = page.getByRole("textbox", { name: copy.draft });
      await expect(draft).not.toHaveValue(original);
      const readDraftText = async () =>
        (await (await page.request.get(sceneApi + "/draft")).json()).text;
      try {
        await draft.press("Control+s");
        await firstWrite;
        await draft.press("Control+z");
        await expect(draft).toHaveValue(original);
        await draft.press("Control+s");
      } finally {
        releaseDraftWrite();
        await page.unrouteAll({ behavior: "wait" });
      }
      await expect.poll(readDraftText, { timeout: 10_000 }).toBe(original);
      await expect(page.getByRole("dialog")).toBeHidden();
      if (locale === "zh-CN") {
        const split = 3;
        const composed = "窗外下了雨。";
        const before = original.slice(0, split);
        const after = original.slice(split);
        await draft.focus();
        await draft.evaluate((input: HTMLTextAreaElement, position) => {
          input.setSelectionRange(position, position);
        }, split);
        const ime = await context.newCDPSession(page);
        try {
          await ime.send("Input.imeSetComposition", {
            text: "chuang",
            selectionStart: 6,
            selectionEnd: 6,
          });
          await ime.send("Input.insertText", { text: composed });
        } finally {
          await ime.detach();
        }
        await expect(draft).toHaveValue(before + composed + after);
        const takeAfterComposition = page
          .getByRole("button", { name: copy.take })
          .first();
        const paragraph = await takeAfterComposition
          .locator("..")
          .locator("p")
          .textContent();
        await takeAfterComposition.click();
        await expect(draft).toHaveValue(
          `${before}${composed}\n\n${paragraph}\n\n${after}`,
        );
        await draft.fill(original);
        await draft.press("Control+s");
        await expect.poll(readDraftText).toBe(original);

        await page.getByRole("button", { name: "收起来源稿" }).click();
        const directionButton = page.getByRole("button", {
          name: "按我的说明写一版",
        });
        const details = page.getByText("写作记录与写法", { exact: true });
        const openRunDetails = async () => {
          await expect(details).toBeVisible();
          if (!(await directionButton.isVisible())) await details.click();
          await expect(directionButton).toBeVisible();
        };
        const reviewDialog = page.getByRole("dialog");
        const directionInput = reviewDialog.getByRole("textbox", {
          name: "想请写手怎么写？",
        });
        const targetInput = reviewDialog.getByRole("spinbutton", {
          name: "目标字数（可不填）",
        });
        const reviewInput = () =>
          reviewDialog.getByRole("button", { name: copy.preview }).click();
        const sendReviewed = () =>
          reviewDialog.getByRole("button", { name: copy.send }).click();
        const raiseBudget = () =>
          reviewDialog
            .getByRole("button", { name: /仅本场提高到 .*美元并开始/u })
            .click();

        await openRunDetails();
        await directionButton.click();
        await directionInput.fill("只留批注");
        await targetInput.fill("1200");
        await reviewInput();
        await reviewDialog.getByRole("button", { name: "取消" }).click();
        await directionButton.click();
        await expect(directionInput).toHaveValue("只留批注");
        await expect(targetInput).toHaveValue("1200");
        await reviewInput();
        const runEndpoint = "**" + runApi;
        await page.route(runEndpoint, async (route) => {
          if (route.request().method() !== "POST") return route.continue();
          await route.fulfill({
            status: 409,
            json: {
              error: {
                code: "scenes.preview_changed",
                message: "请重新查看发送明细。",
                params: {},
              },
            },
          });
        });
        await sendReviewed();
        await expect(page.getByText("请重新查看发送明细。")).toBeVisible();
        await page.unroute(runEndpoint);
        await directionButton.click();
        await expect(directionInput).toHaveValue("只留批注");
        await expect(await page.request.post("/api/auth/logout")).toBeOK();
        await page.reload();
        await expect(
          await page.request.post("/api/auth/login", {
            data: {
              email: email.replace("@", "+scene-runs-zh-cn@"),
              password: `${password}-scene-runs`,
            },
          }),
        ).toBeOK();
        await page.goto(plan + "?view=compare");
        await expect(
          page.getByRole("combobox", { name: copy.version }),
        ).toHaveCount(2);
        await openRunDetails();
        await directionButton.click();
        await expect(directionInput).toHaveValue("只留批注");
        await expect(targetInput).toHaveValue("1200");
        await reviewInput();
        await sendReviewed();
        await raiseBudget();

        const noVersion = page.getByText("这次没有存下新版本。", {
          exact: true,
        });
        await expect(noVersion).toBeVisible({ timeout: 20_000 });
        expect(
          await noVersion.evaluate((node) => node.closest("details")),
        ).toBeNull();
        const outcome = noVersion.locator("..");
        await expect(outcome.getByText(/费用 0\.00044 美元/u)).toBeVisible();
        await expect(outcome.getByText("这一版只留下写手批注。")).toBeVisible();
        expect(await loadVersions()).toHaveLength(2);

        const firstApproaches = runs.find(
          ({ tool }) => tool === "scene_approaches",
        );
        expect(firstApproaches).toBeDefined();
        const historyPage = (url: URL) =>
          url.pathname === runApi && url.searchParams.has("offset");
        for (const note of ["拒绝这组写法", "给我一组新写法"]) {
          await page.goto(plan);
          await page
            .getByRole("button", { name: copy.approaches, exact: true })
            .click();
          await reviewDialog
            .getByRole("textbox", { name: "给写手的备注（可不填）" })
            .fill(note);
          await reviewInput();
          if (note === "给我一组新写法") {
            const before = await (await page.request.get(history)).json();
            await page.route(historyPage, async (route) => {
              await route.fulfill({ json: before });
            });
          }
          await sendReviewed();
          await raiseBudget();
          await expect(page).toHaveURL(/\?view=compare/u);
          await expect
            .poll(
              async () => {
                const [latest] = (await (
                  await page.request.get(history)
                ).json()) as Schema["RunListEntry"][];
                return latest?.input.author_note === note
                  ? latest.finished_at
                  : null;
              },
              { timeout: 20_000 },
            )
            .toBeTruthy();
          if (note === "拒绝这组写法")
            await expect(
              page.getByRole("alert").filter({
                hasText: "模型服务商拒绝生成内容。",
              }),
            ).toBeVisible();
          else
            await expect(
              page.getByRole("status").filter({
                hasText: "写法已准备好，可在下方选用。",
              }),
            ).toBeVisible();
          await expect(
            page.getByRole("checkbox", {
              name: note === "拒绝这组写法" ? /窗板的响声/u : /先听檐下的响动/u,
            }),
          ).toBeVisible();
        }
        await page
          .getByRole("combobox", { name: "写作记录" })
          .selectOption(firstApproaches!.id);
        await expect(
          page.getByRole("checkbox", { name: /窗板的响声/u }),
        ).toBeVisible();
        await page.getByRole("checkbox", { name: /一盏没熄的灯/u }).uncheck();
        await page.getByRole("checkbox", { name: /先让院门开/u }).uncheck();
        await page
          .getByRole("button", { name: /写出勾选的 1 种写法/u })
          .click();
        await expect(
          reviewDialog.getByRole("heading", { name: copy.preview }),
        ).toBeVisible();
        const oldApproachAdmission = page.waitForResponse(
          (response) =>
            new URL(response.url()).pathname === runApi &&
            response.request().method() === "POST",
        );
        await sendReviewed();
        const admission = await oldApproachAdmission;
        if (admission.status() === 409) {
          expect((await admission.json()).error.code).toBe(
            "scenes.budget_reached",
          );
          await raiseBudget();
        } else {
          expect(admission.ok()).toBe(true);
        }
        await expect
          .poll(async () => (await loadVersions()).length, { timeout: 20_000 })
          .toBe(3);
        expect((await loadVersions())[0]?.title).toBe("窗板的响声");
        await page.unroute(historyPage);

        for (const [direction, expected] of [
          ["灯下长断", 1],
          ["灯下短断", 0],
        ] as const) {
          const broken = await page.request.post(api + "/scenes", {
            data: { title: direction },
          });
          await expect(broken).toBeOK();
          const brokenId = ((await broken.json()) as Schema["SceneDetail"]).id;
          const brokenPath = `/p/${id}/scenes/${brokenId}`;
          await page.goto(brokenPath);
          await page.getByRole("button", { name: "按我的说明写一版" }).click();
          await page
            .getByRole("textbox", { name: "想请写手怎么写？" })
            .fill(direction);
          await page
            .getByRole("dialog")
            .getByRole("button", { name: copy.preview })
            .click();
          await page
            .getByRole("dialog")
            .getByRole("button", { name: copy.send })
            .click();
          const brokenHistory = `${runApi}?scene_id=${brokenId}`;
          await expect
            .poll(
              async () => {
                const [run] = (await (
                  await page.request.get(brokenHistory)
                ).json()) as Schema["RunListEntry"][];
                return run?.finished_at;
              },
              { timeout: 20_000 },
            )
            .toBeTruthy();
          const brokenVersions = (await (
            await page.request.get(`${api}/scenes/${brokenId}/versions`)
          ).json()) as Schema["VersionSummary"][];
          expect(brokenVersions).toHaveLength(expected);
          if (expected) {
            expect(brokenVersions[0]?.stop).toBe("failed");
            await expect(page.getByText(/没写完/u).first()).toBeVisible();
          } else {
            await expect(
              page.getByRole("heading", { name: "还没有存下的版本" }),
            ).toBeVisible();
          }
          await capture(
            page,
            expected
              ? "zh-CN-08-broken-version-kept"
              : "zh-CN-09-broken-under-200",
          );
        }

        const writing = await page.request.get(api + "/writing");
        await expect(writing).toBeOK();
        await expect(
          await page.request.put(api + "/writing", {
            data: { ...(await writing.json()), scene_budget_usd: "0" },
          }),
        ).toBeOK();
        const zeroBudgetScene = await page.request.post(api + "/scenes", {
          data: { title: "零额度的场" },
        });
        await expect(zeroBudgetScene).toBeOK();
        const zeroId = ((await zeroBudgetScene.json()) as Schema["SceneDetail"])
          .id;
        await page.goto(`/p/${id}/scenes/${zeroId}`);
        await page
          .getByRole("button", { name: copy.approaches, exact: true })
          .click();
        await reviewInput();
        await sendReviewed();
        const budgetRule = reviewDialog.getByText(
          "额度只在开始前检查，本次费用可能超过新额度，写作不会中途停止。",
        );
        await expect(budgetRule).toHaveCount(0);
        await expect(
          reviewDialog.getByText("每次开始前都询问，这次仍可能收费。"),
        ).toBeVisible();
        await capture(page, "zh-CN-02-zero-budget");
        await reviewDialog.getByRole("button", { name: "取消" }).click();
      }
    } finally {
      await page.request.delete(`/api/me/credentials/${credentialId}`);
    }
  });
}
