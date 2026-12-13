import { expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import labels from "../src/locales/zh-CN/assist.json" with { type: "json" };
import { test } from "./support/smoke";

type Schema = components["schemas"];
const screenshots = process.env.INKSTAGE_ARRANGE_SCREENSHOTS;

test("compares, adopts and undoes an ordering while protecting a changed piece", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account is unavailable.");
  expect(
    (
      await page.request.post("/api/auth/login", {
        data: { email: email.replace("@", "+arrange@"), password },
      })
    ).status(),
  ).toBe(200);
  expect(
    (
      await page.request.post("/api/auth/password", {
        data: {
          current_password: password,
          new_password: password + "-arrange",
        },
      })
    ).status(),
  ).toBe(204);
  expect(
    (await page.request.patch("/api/me", { data: { locale: "zh-CN" } })).ok(),
  ).toBe(true);
  expect(
    (
      await page.request.post("/api/me/credentials", {
        data: {
          provider: "anthropic",
          label: "Ordering fixture",
          key: "invented-key",
          tier_models: { "text.strong": "sample" },
        },
      })
    ).status(),
  ).toBe(201);
  const created = await page.request.post("/api/projects", {
    data: { name: "河边的旧船票", writing_language: "zh-CN" },
  });
  expect(created.status()).toBe(201);
  const project = (await created.json()) as Schema["ProjectOutput"];
  const api = "/api/projects/" + project.id;
  const nodesURL = api + "/outline/nodes";

  async function add(
    title: string,
    state: Schema["State"] = "rough",
    unplaced = false,
  ) {
    const response = await page.request.post(nodesURL, {
      data: { title, state, unplaced },
    });
    expect(response.status()).toBe(201);
    return (await response.json()) as Schema["NodeDetail"];
  }
  async function tree() {
    return (await (
      await page.request.get(nodesURL)
    ).json()) as Schema["OutlineTree"];
  }
  async function capture(state: string) {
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
          path: join(screenshots, `zh-CN-${width}-${state}.png`),
        });
      }
    }
  }

  const fixed = await add("涨潮前的渡船", "fixed");
  const last = await add("河对岸的石阶");
  const first = await add("河边拾到一封信", "rough", true);
  const edited = await add("去认旧船票", "rough", true);
  const spare = await add("渔人提起冬天", "rough", true);
  const run = await page.request.post(api + "/assist/runs", {
    data: {
      tool: "arrange",
      anchor: {},
      input: { note: "Arrangement smoke fixture" },
    },
  });
  expect(run.status()).toBe(202);
  const runId = ((await run.json()) as Schema["RunOutput"]).id;
  await page.goto(`/p/${project.id}?run=${runId}`);
  const proposed = page.getByRole("heading", { name: labels.arrangeProposed });
  await expect(proposed).toBeVisible({ timeout: 20_000 });
  await expect(
    page.getByText(
      labels.arrangeCardCount
        .replace("{{pieces}}", "2")
        .replace("{{gaps}}", "1"),
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: labels.arrangeAdjust }),
  ).toBeVisible();
  await capture("ordering");
  expect((await tree()).unplaced.map(({ id }) => id)).toEqual([
    first.id,
    edited.id,
    spare.id,
  ]);
  await expect(
    await page.request.patch(nodesURL + "/" + edited.id, {
      data: { title: "到船铺认票", revision: edited.revision },
    }),
  ).toBeOK();
  await page.reload();
  const changes = page.getByRole("region", {
    name: labels.arrangeChangedTitle,
  });
  await expect(
    changes.getByText(labels.arrangePieceChanged, { exact: false }),
  ).toBeVisible();
  await expect(
    proposed.locator("..").getByText("是谁拿走了旧船票"),
  ).toBeVisible();
  await expect(changes.getByText(labels.arrangeNeighbourMissing)).toHaveCount(
    0,
  );
  await capture("changed-piece");
  await page.getByRole("checkbox", { name: "到船铺认票" }).uncheck();
  await expect(
    page.getByText(
      labels.arrangeCardCount
        .replace("{{pieces}}", "1")
        .replace("{{gaps}}", "1"),
    ),
  ).toBeVisible();
  const firstMove = page.getByRole("checkbox", { name: first.title });
  const gapMove = page.getByRole("checkbox", { name: "是谁拿走了旧船票" });
  await firstMove.uncheck();
  await gapMove.uncheck();
  await expect(page.getByText(labels.arrangeSelectMove)).toBeVisible();
  await expect(
    page.getByRole("button", { name: labels.adopt, exact: true }),
  ).toBeDisabled();
  await firstMove.check();
  await gapMove.check();
  const other = await page.context().newPage();
  await other.goto(page.url());
  await other.getByRole("checkbox", { name: "到船铺认票" }).uncheck();
  const otherAdopt = other.getByRole("button", {
    name: labels.adopt,
    exact: true,
  });
  await expect(otherAdopt).toBeEnabled();
  await page.getByRole("button", { name: labels.adopt, exact: true }).click();
  const confirm = page.getByRole("dialog");
  await expect(
    confirm.getByText(
      labels.arrangeEffects.replace("{{pieces}}", "1").replace("{{gaps}}", "1"),
    ),
  ).toBeVisible();
  await capture("confirm-ordering");
  await confirm
    .getByRole("button", { name: labels.adopt, exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: labels.undoReview }),
  ).toBeVisible();
  await expect(
    page.getByText(
      labels.arrangeCardCount
        .replace("{{pieces}}", "1")
        .replace("{{gaps}}", "1"),
    ),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByText(
      labels.arrangeCardCount
        .replace("{{pieces}}", "1")
        .replace("{{gaps}}", "1"),
    ),
  ).toBeVisible();
  await page.getByRole("button", { name: labels.undoReview }).click();
  await otherAdopt.click();
  await expect(other.getByText(labels.arrangeAdoptedElsewhere)).toBeVisible();
  await expect(
    other.getByRole("button", { name: labels.undoReview }),
  ).toBeVisible();
  await other.close();
  const adoption = page.getByRole("button", {
    name: labels.undoAdoption,
    exact: true,
  });
  await expect(adoption).toBeVisible();
  await expect(
    page.getByText(first.title, { exact: true }).last(),
  ).toBeVisible();
  expect((await tree()).tree.map(({ id }) => id)).toMatchObject([
    fixed.id,
    first.id,
    expect.any(String),
    last.id,
  ]);
  await capture("undo-preview");
  await adoption.click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: labels.undoAdoption, exact: true })
    .click();
  await expect(
    page.getByText(labels.adoptionUndone, { exact: true }).last(),
  ).toBeVisible();
  expect((await tree()).unplaced.map(({ id }) => id)).toEqual([
    first.id,
    edited.id,
    spare.id,
  ]);
  expect((await tree()).tree.map(({ id }) => id)).toEqual([fixed.id, last.id]);
  await capture("undone");
});
