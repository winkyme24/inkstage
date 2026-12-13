import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

type Schema = components["schemas"];

async function capture(page: Page, name: string) {
  const directory = process.env.INKSTAGE_REVISION_SCREENSHOTS;
  if (!directory) return;
  await mkdir(directory, { recursive: true });
  await page.screenshot({ path: join(directory, name + ".png") });
}

test("revises and continues against exact bases while preserving the draft", async ({
  page,
}) => {
  test.setTimeout(180_000);
  page.setDefaultTimeout(20_000);
  await page.setViewportSize({ width: 1366, height: 768 });
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account was not configured.");
  await expect(
    await page.request.post("/api/auth/login", {
      data: { email: email.replace("@", "+scene-revise@"), password },
    }),
  ).toBeOK();
  await expect(
    await page.request.post("/api/auth/password", {
      data: { current_password: password, new_password: password + "-revise" },
    }),
  ).toBeOK();
  await expect(
    await page.request.patch("/api/me", { data: { locale: "zh-CN" } }),
  ).toBeOK();
  await expect(
    await page.request.post("/api/me/credentials", {
      data: {
        provider: "anthropic",
        label: "Revision browser fixture",
        key: "invented-key",
        priority: 100,
        tier_models: { "text.strong": "sample" },
      } satisfies Schema["CredentialCreate"],
    }),
  ).toBeOK();
  const project = await page.request.post("/api/projects", {
    data: { name: "雨后的石阶", writing_language: "zh-CN" },
  });
  await expect(project).toBeOK();
  const projectId = ((await project.json()) as Schema["ProjectOutput"]).id;
  const api = `/api/projects/${projectId}`;
  const settings = await page.request.get(api + "/writing");
  await expect(settings).toBeOK();
  await expect(
    await page.request.put(api + "/writing", {
      data: { ...(await settings.json()), scene_budget_usd: "0" },
    }),
  ).toBeOK();
  const created = await page.request.post(api + "/scenes", {
    data: { title: "回廊", placement: { placed: true } },
  });
  await expect(created).toBeOK();
  const sceneId = ((await created.json()) as Schema["SceneDetail"]).id;
  const sceneApi = `${api}/scenes/${sceneId}`;
  const path = `/p/${projectId}/scenes/${sceneId}`;
  const kept = "雨顺着瓦片落下，石阶上有一行浅浅的脚印。";
  const moved =
    "她走到回廊尽头，听见有人轻轻关门。隔着半扇窗纸，她认出了那把旧伞，便把手里的灯往外送了送。";
  const original = kept + "\n\n" + moved;
  const newParagraph = "绿釉罐滚过了门槛。";
  const continuation = "石阶还湿着，有人把扫帚靠在墙边。";
  const dialog = page.getByRole("dialog");
  const preview = dialog.getByRole("button", { name: "查看发送明细" });
  const send = dialog.getByRole("button", { name: "发送并开始" });
  const cancel = dialog.getByRole("button", { name: "取消" });
  const instructions = dialog.getByRole("textbox", {
    name: "说明",
    exact: true,
  });
  const revise = page.getByRole("button", { name: "照说明改写", exact: true });
  const draft = page.getByRole("textbox", { name: "工作稿", exact: true });

  async function confirmBudget(screenshot?: string) {
    await send.click();
    await expect(dialog).toHaveAccessibleName("确认这一场的预算");
    await expect(
      dialog.getByText("每次开始前都询问，这次仍可能收费。"),
    ).toBeVisible();
    await expect(dialog.getByText(/本次费用可能超过新额度/u)).toHaveCount(0);
    if (screenshot) await capture(page, screenshot);
    await dialog.getByRole("button", { name: "确认并开始" }).click();
    await expect(dialog).toBeHidden();
  }

  await page.goto(path + "?view=write");
  await draft.fill(original);
  await revise.click();
  await expect(
    dialog.getByRole("region", { name: "原文 · 工作稿" }),
  ).toContainText(kept);
  await expect(preview).toBeDisabled();
  await instructions.fill("校样改写");
  await preview.click();
  await expect(send).toBeEnabled();
  await expect(dialog).toHaveAccessibleName("照说明改写 · 工作稿");
  await expect(dialog.getByText("结果另存为新版，工作稿保持原样。")).toHaveCSS(
    "font-size",
    "14px",
  );
  await expect(
    dialog.getByRole("region", { name: "原文 · 工作稿" }),
  ).toContainText(kept);
  await expect(
    dialog.getByText("说明 校样改写", { exact: true }),
  ).toBeInViewport();
  await capture(page, "01-revise-preview-1366");
  await cancel.click();
  await expect(instructions).toHaveValue("校样改写");
  await cancel.click();
  await page.reload();
  await expect(draft).toHaveValue(original);
  await revise.click();
  await expect(instructions).toHaveValue("校样改写");
  await preview.click();
  await confirmBudget("02-revise-budget-1366");
  await expect(page).toHaveURL(/\?view=compare$/u);

  const revised = page.getByRole("article").filter({
    has: page.getByRole("heading", { name: "改写稿 · 第 2 版", exact: true }),
  });
  await expect(revised.getByText("＝ 未改", { exact: true })).toHaveCount(2);
  await expect(revised.getByText("✎ 已改写", { exact: true })).toHaveCount(1);
  await expect(revised.getByText("与第 1 版整段相同即为未改")).toBeVisible();
  await expect(revised.getByText("✎ 已改写", { exact: true })).toHaveCSS(
    "font-size",
    "13px",
  );
  await expect(revised.getByText(newParagraph, { exact: true })).toBeVisible();
  await expect(
    page.getByRole("region", { name: "底稿 · 第 1 版", exact: true }),
  ).toContainText(kept);
  await capture(page, "03-revise-compare-1366");
  await page.setViewportSize({ width: 1920, height: 1080 });
  await capture(page, "04-revise-compare-1920");
  await page.setViewportSize({ width: 1050, height: 768 });
  await expect(revised).toBeVisible();
  const baseSwitch = page.getByRole("button", {
    name: "底稿 · 第 1 版",
    exact: true,
  });
  await baseSwitch.click();
  await expect(baseSwitch).toHaveAttribute("aria-pressed", "true");
  await expect(baseSwitch).toHaveCSS("border-bottom-width", "3px");
  await expect(
    page.getByRole("region", { name: "底稿 · 第 1 版", exact: true }),
  ).toBeVisible();
  await capture(page, "05-revise-base-1050");

  await page.setViewportSize({ width: 1920, height: 1080 });
  await revised.getByRole("button", { name: "接着写", exact: true }).click();
  await expect(
    dialog.getByRole("region", { name: "原文 · 第 2 版" }),
  ).toContainText(newParagraph);
  await dialog
    .getByRole("textbox", { name: "说明（可不填）" })
    .fill("重复开头再接着写");
  await preview.click();
  await expect(send).toBeEnabled();
  await expect(dialog).toHaveAccessibleName("接着写 · 第 2 版");
  await capture(page, "06-continue-preview-1920");
  await confirmBudget();
  const continued = page.getByRole("article").filter({
    has: page.getByRole("heading", { name: "续写稿 · 第 3 版", exact: true }),
  });
  await expect(
    continued.getByText("底稿 78 字完整保留，已去掉写手重复写出的开头。"),
  ).toBeVisible();
  const continuedBase = page.getByRole("region", {
    name: "底稿 · 第 2 版",
    exact: true,
  });
  await expect(
    continuedBase.getByText(newParagraph, { exact: true }),
  ).toBeVisible();
  await expect(continuedBase.getByText(/未改|已改写|从这里接写/u)).toHaveCount(
    0,
  );
  const seam = continued.getByText("从这里接写", { exact: true });
  await expect(seam).toHaveCSS("font-size", "13px");
  await expect(seam).toHaveCSS("border-top-width", "1px");
  await expect(seam.locator("xpath=following-sibling::p")).toHaveText(
    continuation,
  );
  await expect(continued.getByText(continuation, { exact: true })).toHaveCount(
    1,
  );
  await expect(continued.getByText(newParagraph, { exact: true })).toHaveCount(
    1,
  );
  await capture(page, "07-continue-result-1920");

  await continued
    .getByRole("button", { name: "照说明改写", exact: true })
    .click();
  await instructions.fill("校样截断");
  await preview.click();
  await confirmBudget();
  const cut = page.getByRole("article").filter({
    has: page.getByRole("heading", { name: "改写稿 · 第 4 版", exact: true }),
  });
  await expect(cut.getByText(/缺少原文的结尾/u)).toBeVisible();
  await expect(
    cut.getByRole("button", { name: "接着写", exact: true }),
  ).toHaveCount(0);
  await cut.getByRole("button", { name: "重新改写原文" }).click();
  await expect(
    dialog.getByRole("region", { name: "原文 · 第 3 版" }),
  ).toContainText(continuation);
  await cancel.click();

  await page.goto(path + "?view=write");
  await expect(draft).toHaveValue(original);
  const saved = await page.request.get(sceneApi + "/draft");
  await expect(saved).toBeOK();
  expect(((await saved.json()) as Schema["DraftResponse"]).text).toBe(original);
  const beforeRefusal = await page.request.get(api + "/assist/runs", {
    params: { scene_id: sceneId },
  });
  await expect(beforeRefusal).toBeOK();
  const runs = (await beforeRefusal.json()) as Schema["RunListEntry"][];
  const full = (original + "\n\n").repeat(500).slice(0, 30_000);
  await draft.fill(full);
  await revise.click();
  await instructions.fill("缩短结尾");
  await preview.click();
  await expect(
    dialog.getByText(
      /30,000 字，当前模型最多可改写 7,791 字。请分场或选较短的底稿/u,
    ),
  ).toBeVisible();
  await expect(dialog.getByText(/未发送，原文不变/u)).toBeVisible();
  await expect(send).toBeDisabled();
  await capture(page, "08-revise-no-room-1920");
  await cancel.click();
  await expect(instructions).toHaveValue("缩短结尾");
  await cancel.click();
  await page.getByRole("button", { name: "接着写", exact: true }).click();
  await preview.click();
  await expect(
    dialog.getByText(/请另起一场接着写，或选择较短的底稿/u),
  ).toBeVisible();
  await expect(dialog.getByText(/未发送，原文不变/u)).toBeVisible();
  await expect(send).toBeDisabled();
  await capture(page, "09-continue-no-room-1920");
  await cancel.click();
  await cancel.click();
  await expect(draft).toHaveValue(full);
  const afterRefusal = await page.request.get(api + "/assist/runs", {
    params: { scene_id: sceneId },
  });
  await expect(afterRefusal).toBeOK();
  expect((await afterRefusal.json()) as Schema["RunListEntry"][]).toHaveLength(
    runs.length,
  );
});
