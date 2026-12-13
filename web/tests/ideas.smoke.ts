import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { expect } from "@playwright/test";
import type { Page } from "@playwright/test";
import type { components } from "../src/api/schema";
import { test } from "./support/smoke";

const labels = {
  en: {
    heading: "Idea pool",
    empty: "No matching ideas",
    capture: "Capture an idea",
    draft: "New idea",
    text: "A paper kite lands on the glass roof.",
    convert: "Turn into an unplaced node",
    create: "Create unplaced node",
    delete: "Delete idea",
    trash: "Recently deleted",
    restore: "Restore idea",
    emptyTrash: "No recently deleted ideas",
  },
  "zh-CN": {
    heading: "点子池",
    empty: "没有符合筛选的点子",
    capture: "记点子",
    draft: "记个点子",
    text: "一只纸风筝落在玻璃顶上。",
    convert: "转为未安放节点",
    create: "创建未安放节点",
    delete: "删除点子",
    trash: "最近删除",
    restore: "恢复点子",
    emptyTrash: "最近没有删除的点子",
  },
};

async function captureState(page: Page, prefix: string, state: string) {
  const directory = process.env.INKSTAGE_IDEAS_SCREENSHOTS;
  if (!directory) return;
  await mkdir(directory, { recursive: true });
  await page.screenshot({
    path: join(directory, `${prefix}-${state}.png`),
    fullPage: true,
  });
}

for (const locale of ["en", "zh-CN"] as const) {
  for (const [width, height] of [
    [1366, 768],
    [1920, 1080],
  ] as const) {
    const name = `${locale}-${width}x${height}`;
    test(`uses the idea pool against SQLite at ${name}`, async ({ page }) => {
      const email = process.env.INKSTAGE_SMOKE_EMAIL;
      const password = process.env.INKSTAGE_SMOKE_PASSWORD;
      if (!email || !password)
        throw new Error("Smoke account was not configured.");
      const text = labels[locale];
      await expect(
        await page.request.post("/api/auth/login", {
          data: { email, password },
        }),
      ).toBeOK();
      await expect(
        await page.request.patch("/api/me", { data: { locale } }),
      ).toBeOK();
      const project = await page.request.post("/api/projects", {
        data: {
          name: locale === "en" ? "A garden above the city" : "屋顶上的花园",
          writing_language: locale,
        },
      });
      await expect(project).toBeOK();
      const { id } =
        (await project.json()) as components["schemas"]["ProjectOutput"];
      const path = `/p/${id}/ideas`;
      const api = `/api/projects/${id}`;
      const violations: string[] = [];
      page.on("console", (message) => {
        if (
          /content security policy|securitypolicyviolation/iu.test(
            message.text(),
          )
        ) {
          violations.push(message.text());
        }
      });
      try {
        await page.setViewportSize({ width, height });
        await page.goto(path);
        await expect(
          page.getByRole("heading", { name: text.heading }),
        ).toBeVisible();
        await expect(page.getByText(text.empty, { exact: true })).toBeVisible();
        await captureState(page, name, "empty");
        const open = page
          .getByRole("banner")
          .getByRole("button", { name: text.capture });
        await open.click();
        const dialog = page.getByRole("dialog");
        const draft = dialog.getByRole("textbox", { name: text.draft });
        await expect(draft).toBeFocused();
        await draft.fill(text.text);
        await draft.dispatchEvent("compositionstart");
        await draft.press("Enter");
        await expect(dialog).toBeVisible();
        await draft.dispatchEvent("compositionend");
        await captureState(page, name, "capture");
        await draft.fill(text.text);
        await draft.press("Enter");
        await expect(dialog).toBeHidden();
        await expect(open).toBeFocused();
        await expect(page.getByText(text.text, { exact: true })).toBeVisible();
        await captureState(page, name, "loaded");
        await page.getByRole("button", { name: text.convert }).press("Enter");
        await expect(dialog).toBeVisible();
        await captureState(page, name, "conversion");
        await dialog.getByRole("button", { name: text.create }).click();
        await expect(dialog).toBeHidden();
        const outline = await page.request.get(`${api}/outline/nodes`);
        await expect(outline).toBeOK();
        const { unplaced } =
          (await outline.json()) as components["schemas"]["OutlineTree"];
        expect(unplaced.map((node) => node.title)).toEqual([text.text]);
        await page.getByRole("button", { name: text.delete }).click();
        await dialog.getByRole("button", { name: text.delete }).press("Enter");
        await expect(page.getByText(text.empty, { exact: true })).toBeVisible();
        await page.getByRole("link", { name: text.trash }).click();
        const restore = page.getByRole("button", { name: text.restore });
        await expect(restore).toBeVisible();
        await captureState(page, name, "trash");
        await restore.press("Enter");
        await expect(
          page.getByText(text.emptyTrash, { exact: true }),
        ).toBeVisible();
        expect(violations).toEqual([]);
      } finally {
        await page.request.patch("/api/me", { data: { locale: "en" } });
      }
    });
  }
}
