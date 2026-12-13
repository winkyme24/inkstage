import { expect } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import en from "../src/locales/en/assist.json" with { type: "json" };
import zh from "../src/locales/zh-CN/assist.json" with { type: "json" };
import { test } from "./support/smoke";

type Schema = components["schemas"];
const pasted = [
  "小满收到一封湿透的信，信上只剩一个渡口的名字。",
  "她在旧量水尺上划了一道线，提醒后来的人看清水势。",
  "巡夜人把灯移到渡口东侧，等最后一班船靠岸。",
].join("\n\n");
const edited = "小满把信拆开，发现墨迹晕成一张看不清的河道图。";
const screenshots = process.env.INKSTAGE_ADOPTION_SCREENSHOTS;

async function capture(page: Page, locale: string, state: string) {
  for (const [width, height] of [
    [1366, 768],
    [1920, 1080],
  ] as const) {
    await page.setViewportSize({ width, height });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    if (screenshots) {
      await mkdir(screenshots, { recursive: true });
      await page.screenshot({
        path: join(screenshots, `${locale}-${width}-${state}.png`),
      });
    }
  }
}

test.afterEach(async ({ page }) => {
  const reset = await page.request.patch("/api/me", { data: { locale: "en" } });
  if (reset.status() !== 401) expect(reset.ok()).toBe(true);
});

for (const locale of ["zh-CN", "en"] as const) {
  test(`pastes, adopts, edits and undoes a real outline in ${locale}`, async ({
    page,
  }) => {
    test.setTimeout(120_000);
    const labels = locale === "en" ? en : zh;
    const activate = (control: Locator) =>
      locale === "en" ? control.press("Enter") : control.click();
    const email = process.env.INKSTAGE_SMOKE_EMAIL;
    const password = process.env.INKSTAGE_SMOKE_PASSWORD;
    if (!email || !password)
      throw new Error("Smoke account was not configured");
    expect(
      (
        await page.request.post("/api/auth/login", {
          data: { email, password },
        })
      ).ok(),
    ).toBe(true);
    expect(
      (await page.request.patch("/api/me", { data: { locale } })).ok(),
    ).toBe(true);
    expect(
      (
        await page.request.post("/api/me/credentials", {
          data: {
            provider: "anthropic",
            label: "Browser fixture " + locale,
            key: "invented-key",
            priority: 100,
            tier_models: { "text.strong": "sample", "text.fast": "sample" },
          } satisfies Schema["CredentialCreate"],
        })
      ).status(),
    ).toBe(201);
    const created = await page.request.post("/api/projects", {
      data: {
        name: "堤岸的回信",
        writing_language: "zh-CN",
      } satisfies Schema["ProjectCreate"],
    });
    expect(created.status()).toBe(201);
    const project = (await created.json()) as Schema["ProjectOutput"];
    const route = `/p/${project.id}`;
    const api = `/api/projects/${project.id}`;
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.goto(route);
    await activate(
      page.getByRole("button", { name: labels.pasteOutline, exact: true }),
    );
    await page.getByRole("textbox", { name: labels.pasteOutline }).fill(pasted);
    await capture(page, locale, "paste");
    await activate(
      page.getByRole("button", { name: labels.start, exact: true }),
    );
    const draftBody = page.getByRole("textbox", {
      name: labels.draftNodeBody.replace("{{title}}", "渡口灯"),
    });
    await expect(draftBody).toHaveValue(/巡夜人把灯移到渡口东侧/u);
    await draftBody.fill("巡夜人添了一小勺油，等最后一班船靠岸。");
    const runPage = page.url();
    await page.reload();
    await expect(draftBody).toHaveValue(
      "巡夜人添了一小勺油，等最后一班船靠岸。",
    );
    await capture(page, locale, "adoption-draft");
    await activate(
      page.getByRole("button", { name: labels.adopt, exact: true }),
    );
    const adoptionResponse = page.waitForResponse(
      (response) =>
        response.url().endsWith("/adopt") &&
        response.request().method() === "POST",
    );
    await activate(
      page
        .getByRole("dialog")
        .getByRole("button", { name: labels.adopt, exact: true }),
    );
    const response = await adoptionResponse;
    expect(response.status()).toBe(201);
    const adoption = (await response.json()) as Schema["AdoptionOutput"];
    const first = adoption.nodes[0];
    expect(first?.title).toBe("河堤来信");
    if (!first) throw new Error("No node was adopted");
    const id = first.id;
    await page.goto(`${route}?node=${id}`);
    const body = page.getByLabel(locale === "en" ? "Body" : "正文", {
      exact: true,
    });
    await expect(body).toHaveValue(/小满收到一封湿透的信/u);
    await body.fill(edited);
    const saved = page.waitForResponse(
      (reply) =>
        reply.url().endsWith(`/outline/nodes/${id}`) &&
        reply.request().method() === "PATCH",
    );
    await body.press("Control+s");
    expect((await saved).ok()).toBe(true);
    await page.goto(runPage);
    await activate(page.getByRole("button", { name: labels.undoReview }));
    await expect(page.getByText(labels.undoReasonEdited)).toBeVisible();
    await expect(
      page.getByText("河堤来信", { exact: true }).last(),
    ).toBeVisible();
    await capture(page, locale, "undo-preview");
    await activate(
      page.getByRole("button", { name: labels.undoRest, exact: true }),
    );
    const dialog = page.getByRole("dialog", { name: labels.confirmUndoRest });
    await expect(dialog).toBeVisible();
    await capture(page, locale, "undo-confirm");
    const undone = page.waitForResponse(
      (reply) =>
        reply.url().endsWith("/undo") && reply.request().method() === "POST",
    );
    await activate(
      dialog.getByRole("button", { name: labels.undoRest, exact: true }),
    );
    const undo = await undone;
    expect(undo.ok()).toBe(true);
    const report = (await undo.json()) as Schema["UndoReport"];
    expect(report.removed_node_ids).toHaveLength(2);
    expect(report.kept).toMatchObject([{ id, kind: "node", reason: "edited" }]);
    const outline = await page.request.get(api + "/outline/nodes");
    expect(await outline.json()).toMatchObject({
      tree: [{ id, title: "河堤来信" }],
    });
    const kept = await page.request.get(`${api}/outline/nodes/${id}`);
    expect(await kept.json()).toMatchObject({ id, body: edited });
    await expect(
      page.getByText(labels.adoptionUndone, { exact: true }).last(),
    ).toBeVisible();
    await capture(page, locale, "undo-result");

    if (locale === "zh-CN") {
      const add = async (title: string, state: Schema["State"] = "rough") => {
        const response = await page.request.post(api + "/outline/nodes", {
          data: {
            title,
            state,
            pinned: false,
            unplaced: false,
          } satisfies Schema["OutlineCreate"],
        });
        expect(response.status()).toBe(201);
        return (await response.json()) as Schema["NodeDetail"];
      };
      const left = await add("暴雨压过河堤");
      const gap = await add("小满怎样到对岸", "open");
      const right = await add("渡口的灯亮了");
      const bridge = await page.request.post(api + "/assist/runs", {
        data: {
          tool: "bridge",
          anchor: { after_id: left.id, before_id: right.id },
          input: {},
        } satisfies Schema["RunCreate"],
      });
      expect(bridge.status()).toBe(202);
      const bridgeRun = (await bridge.json()) as Schema["RunOutput"];
      const bridgePage = `${route}?run=${bridgeRun.id}&after=${left.id}&before=${right.id}`;
      await page.goto(bridgePage);
      await activate(
        page.getByRole("button", { name: "用引绳过河", exact: true }),
      );
      await expect(
        page.getByText(labels.replaceGap.replace("{{title}}", gap.title)),
      ).toBeVisible();
      await page
        .getByRole("textbox", {
          name: labels.draftNodeBody.replace("{{title}}", "灯光照在绳上"),
        })
        .fill("巡夜人把灯放得更低，水上那段绳影终于连到了对岸。");
      await capture(page, locale, "bridge-draft");
    }
  });
}
