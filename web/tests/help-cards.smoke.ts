import { expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import labels from "../src/locales/zh-CN/assist.json" with { type: "json" };
import patterns from "../src/locales/zh-CN/patterns.json" with { type: "json" };
import { test } from "./support/smoke";

type Schema = components["schemas"];

test("reuses a matched figure, writes a hidden field and follows a finding", async ({
  page,
}) => {
  test.setTimeout(150_000);
  const email = process.env.INKSTAGE_SMOKE_EMAIL;
  const password = process.env.INKSTAGE_SMOKE_PASSWORD;
  if (!email || !password) throw new Error("Smoke account unavailable.");
  await expect(
    await page.request.post("/api/auth/login", {
      data: { email: email.replace("@", "+help-cards@"), password },
    }),
  ).toBeOK();
  await expect(
    await page.request.post("/api/auth/password", {
      data: {
        current_password: password,
        new_password: password + "-help-cards",
      },
    }),
  ).toBeOK();
  await expect(
    await page.request.patch("/api/me", { data: { locale: "zh-CN" } }),
  ).toBeOK();
  await expect(
    await page.request.post("/api/me/credentials", {
      data: {
        provider: "anthropic",
        label: "Cast fixture",
        key: "invented-key",
        tier_models: { "text.strong": "sample" },
      },
    }),
  ).toBeOK();
  const created = await page.request.post("/api/projects", {
    data: { name: "渡口的钟", writing_language: "zh-CN" },
  });
  await expect(created).toBeOK();
  const project = (await created.json()) as Schema["ProjectOutput"];
  const base = "/api/projects/" + project.id;
  const existing = await page.request.post(base + "/entities", {
    data: {
      name: "许师傅",
      aliases: ["守钟人"],
      kind: "character",
      data: { persona: { role: "守渡口的钟" } },
    },
  });
  await expect(existing).toBeOK();
  const card = (await existing.json()) as Schema["EntityOutput"];
  const excerpt = "渡船刚离岸，钟楼就响了三声。";
  for (const [title, body] of [
    ["渡船开航", excerpt],
    ["最后一班船停了", "渡口只剩一盏灯。"],
  ])
    await expect(
      await page.request.post(base + "/outline/nodes", {
        data: { title, body },
      }),
    ).toBeOK();

  async function capture(state: string) {
    const folder = process.env.INKSTAGE_HELP_CARDS_SCREENSHOTS;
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
      if (folder) {
        await mkdir(folder, { recursive: true });
        await page.screenshot({
          path: join(folder, `zh-CN-${width}-${state}.png`),
        });
      }
    }
  }

  async function run(
    tool: Schema["RunCreate"]["tool"],
    note: string,
    anchor: Schema["Anchor"] = {},
  ) {
    const response = await page.request.post(base + "/assist/runs", {
      data: { tool, anchor, input: { note } },
    });
    expect(response.status()).toBe(202);
    const { id } = (await response.json()) as Schema["RunOutput"];
    await page.goto(`/p/${project.id}?run=${id}`);
  }
  const adopt = () =>
    page.getByRole("button", { name: labels.adopt, exact: true });
  const dialog = page.getByRole("dialog");

  await run("enrich_cast", "Cast smoke fixture");
  await adopt().click({ timeout: 20_000 });
  await expect(dialog.getByText(labels.figureMatchHelp)).toBeVisible();
  await capture("matching-card");
  await dialog
    .getByRole("combobox", { name: labels.figureMatch })
    .selectOption(card.id);
  await expect(
    dialog.getByRole("heading", {
      name: labels.figureReuseTitle.replace("{{name}}", card.name),
    }),
  ).toBeVisible();
  await expect(dialog.getByText("守渡口的钟", { exact: true })).toBeVisible();
  await expect(
    dialog.getByRole("textbox", { name: labels.cardName }),
  ).toHaveCount(0);
  await capture("reuse-card");
  await dialog.getByRole("button", { name: labels.adopt, exact: true }).click();
  await expect(
    page.getByRole("button", { name: labels.undoReview }),
  ).toBeVisible();
  const afterReuse = await page.request.get(base + "/entities");
  expect(
    ((await afterReuse.json()) as Schema["EntityOutput"][]).map(({ id }) => id),
  ).toEqual([card.id]);

  await run("enrich_cast", "Cast smoke fixture");
  await page
    .getByRole("button", { name: /修表的阿杏/u })
    .click({ timeout: 20_000 });
  await adopt().click();
  await dialog
    .getByRole("textbox", { name: labels.cardHiddenMotive })
    .fill("想让冬天也能开船。");
  await expect(dialog.getByText("许师傅", { exact: true })).toBeVisible();
  await expect(dialog.getByText("纸伞客", { exact: true })).toBeVisible();
  await expect(dialog.getByText(labels.figureTieNotWritten)).toHaveCount(1);
  await expect(dialog.getByText(labels.figureUnplaced)).toBeVisible();
  await expect(
    dialog.getByRole("heading", { name: labels.confirmAdoption }),
  ).toBeInViewport();
  await expect(dialog.getByText(labels.adoptionUndoHelp)).toBeInViewport();
  await expect(
    dialog.getByRole("button", { name: labels.adopt, exact: true }),
  ).toBeInViewport();
  await capture("card-hidden-side");
  await dialog.getByRole("button", { name: labels.adopt, exact: true }).click();
  await expect(
    page.getByRole("button", { name: labels.undoReview }),
  ).toBeVisible();
  const saved = (await (
    await page.request.get(base + "/entities")
  ).json()) as Schema["EntityOutput"][];
  expect(saved.find(({ name }) => name === "修表的阿杏")?.data).toMatchObject({
    true_self: { motive: "想让冬天也能开船。" },
  });

  await run("enrich_cast", "Cast smoke fixture");
  await page
    .getByRole("button", { name: /拾贝人/u })
    .click({ timeout: 20_000 });
  await adopt().click();
  const localMotive = "想把碎贝壳拼成一只船。";
  await dialog
    .getByRole("textbox", { name: labels.cardHiddenMotive })
    .fill(localMotive);
  const runId = new URL(page.url()).searchParams.get("run");
  const cast = (await (
    await page.request.get(`${base}/assist/runs/${runId}`)
  ).json()) as Schema["RunDetail"];
  const option = cast.items.find(({ content }) => content.name === "拾贝人");
  if (!option) throw new Error("Missing fixture option.");
  const figure = option.content as Schema["FigureContent"];
  const adopted = await page.request.post(
    `${base}/assist/runs/${runId}/items/${option.id}/adopt`,
    {
      data: { nodes: figure.nodes, cards: figure.cards },
    },
  );
  await expect(adopted).toBeOK();
  await dialog.getByRole("button", { name: labels.adopt, exact: true }).click();
  await expect(
    page.getByRole("heading", { name: labels.figureLocalDraft }),
  ).toBeVisible();
  await expect(page.getByText(localMotive, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: labels.sendIdea }).click();
  await expect(
    dialog.getByRole("textbox", { name: labels.ideaText }),
  ).toHaveValue(new RegExp(localMotive));
  await page.keyboard.press("Escape");

  const boundaries = [];
  for (const title of ["清点铜片", "给船系绳"]) {
    const response = await page.request.post(base + "/outline/nodes", {
      data: { title },
    });
    await expect(response).toBeOK();
    boundaries.push((await response.json()) as Schema["NodeDetail"]);
  }
  const [left, right] = boundaries;
  await run("enrich_cast", "Cast smoke fixture", {
    after_id: left!.id,
    before_id: right!.id,
  });
  await page
    .getByRole("button", { name: /拾贝人/u })
    .click({ timeout: 20_000 });
  await adopt().click();
  const orphanedMotive = "想攒钱换一只新水壶。";
  // Change the proposed name so the previous adoption does not select a match.
  await dialog
    .getByRole("textbox", { name: labels.cardName })
    .fill("带水壶的人");
  await dialog
    .getByRole("textbox", { name: labels.cardHiddenMotive })
    .fill(orphanedMotive);
  await page.keyboard.press("Escape");
  await expect(
    await page.request.delete(
      `${base}/outline/nodes/${left!.id}?revision=${left!.revision}`,
    ),
  ).toBeOK();
  await page.reload();
  await page.getByRole("button", { name: /拾贝人/u }).click();
  await expect(adopt()).toBeDisabled();
  await expect(page.getByText(orphanedMotive, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: labels.sendIdea }).click();
  await expect(
    dialog.getByRole("textbox", { name: labels.ideaText }),
  ).toHaveValue(new RegExp(orphanedMotive));
  await page.keyboard.press("Escape");

  await run("stress_test", "Finding smoke fixture");
  await expect(
    page.getByRole("button", { name: labels.makeFindingGap }),
  ).toBeVisible({ timeout: 20_000 });
  await capture("findings");
  await page
    .getByRole("button", { name: labels.makeFindingGap })
    .click({ timeout: 20_000 });
  await capture("finding-gap");
  await dialog
    .getByRole("button", { name: patterns.save, exact: true })
    .click();
  await expect(page.getByText(labels.findingGapSaved)).toBeVisible();
  await page.reload();
  await expect(page.getByText(labels.findingGapSaved)).toBeVisible();
  await expect(
    page.getByRole("button", { name: labels.makeFindingGap }),
  ).toBeDisabled();
  await page.getByRole("button", { name: labels.findingRule }).click();
  const savedRuleDraft = "停航前先交代哪一班船还能靠岸。";
  await dialog
    .getByRole("textbox", { name: labels.findingRuleText })
    .fill(savedRuleDraft);
  await capture("finding-rule");
  await page.route(
    "**/assist/runs/*/items/*",
    async (route) => {
      const response = await route.fetch();
      expect(response.status()).toBe(200);
      await route.abort("failed");
    },
    { times: 1 },
  );
  await dialog
    .getByRole("button", { name: patterns.save, exact: true })
    .click();
  await expect(page.getByText(labels.findingRuleSaved)).toBeVisible();
  await page.reload();
  await expect(page.getByText(labels.findingRuleSaved)).toBeVisible();
  await page.getByRole("button", { name: labels.editFindingRuleDraft }).click();
  await expect(
    dialog.getByRole("textbox", { name: labels.findingRuleText }),
  ).toHaveValue(savedRuleDraft);
  await expect(
    dialog.getByRole("button", { name: patterns.save, exact: true }),
  ).toBeDisabled();
  await page.keyboard.press("Escape");
  const rules = await page.request.get(base + "/rules");
  expect(await rules.json()).toHaveLength(1);
  await page.getByRole("button", { name: labels.markFindingResolved }).click();
  await expect(
    page.getByText(labels.findingFixed, { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: labels.sendIdea }).click();
  await expect(
    dialog.getByRole("textbox", { name: labels.ideaText }),
  ).toHaveValue(/没有交代船为什么在天黑前停航。/);
  await dialog.getByRole("button", { name: labels.sendIdea }).click();
  await expect(
    page.getByRole("link", { name: labels.ideaSaved }),
  ).toBeVisible();
  await capture("findings-saved");
  await page.getByRole("button", { name: labels.followFinding }).click();
  await expect(
    page.getByRole("textbox", { name: labels.instructions }),
  ).toHaveValue("没有交代船为什么在天黑前停航。");
  await expect(
    page.getByRole("region", { name: labels.anchor }).getByText(excerpt),
  ).toBeVisible();
  await expect(
    page
      .getByRole("region", { name: labels.anchor })
      .getByText("渡口只剩一盏灯。"),
  ).toBeVisible();
  await expect(
    page
      .getByRole("region", { name: labels.anchor })
      .getByText("没有交代船为什么在天黑前停航。", { exact: true }),
  ).toHaveCount(2);
  await capture("follow-finding");
  await page.goto(`/p/${project.id}?help=history`);
  await expect(page.getByRole("table")).toBeVisible();
  await capture("help-history");
  await page.goto(`/p/${project.id}?help=adoptions`);
  await expect(
    page
      .getByRole("region", { name: labels.adoptionHistory })
      .getByRole("button", { expanded: false })
      .first(),
  ).toBeVisible();
  await capture("adoption-history");
});
