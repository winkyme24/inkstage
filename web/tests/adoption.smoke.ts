import { expect as playwrightExpect } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import en from "../src/locales/en/assist.json" with { type: "json" };
import enCommon from "../src/locales/en/common.json" with { type: "json" };
import zh from "../src/locales/zh-CN/assist.json" with { type: "json" };
import zhCommon from "../src/locales/zh-CN/common.json" with { type: "json" };
import { test } from "./support/smoke";

type Schema = components["schemas"];
const expect = playwrightExpect.configure({ timeout: 15_000 });
const pasted = [
  "小满收到一封湿透的信，信上只剩一个渡口的名字。",
  "她在旧量水尺上划了一道线，提醒后来的人看清水势。",
  "巡夜人把灯移到渡口东侧，等最后一班船靠岸。",
].join("\n\n");
const edited = "小满把信拆开，发现墨迹晕成一张看不清的河道图。";
const screenshots = process.env.INKSTAGE_ADOPTION_SCREENSHOTS;
let fixtureProject: string | undefined;
let fixtureCredential: string | undefined;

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
  if (fixtureProject) {
    const path = `/api/projects/${fixtureProject}`;
    fixtureProject = undefined;
    expect((await page.request.delete(path)).ok()).toBe(true);
  }
  if (fixtureCredential) {
    const path = `/api/me/credentials/${fixtureCredential}`;
    fixtureCredential = undefined;
    expect((await page.request.delete(path)).ok()).toBe(true);
  }
});

for (const locale of ["zh-CN", "en"] as const) {
  test(`pastes, adopts, edits and undoes a real outline in ${locale}`, async ({
    page,
  }) => {
    test.setTimeout(180_000);
    const labels = locale === "en" ? en : zh;
    const common = locale === "en" ? enCommon : zhCommon;
    const activate = (control: Locator) =>
      locale === "en" ? control.press("Enter") : control.click();
    const email = process.env.INKSTAGE_SMOKE_EMAIL;
    const password = process.env.INKSTAGE_SMOKE_PASSWORD;
    if (!email || !password)
      throw new Error("Smoke account was not configured");
    const login = await page.request.post("/api/auth/login", {
      data: {
        email: email.replace("@", `+adoption-${locale.toLowerCase()}@`),
        password,
      },
    });
    expect(login.status()).toBe(200);
    const passwordChange = await page.request.post("/api/auth/password", {
      data: {
        current_password: password,
        new_password: `${password}-adoption`,
      },
    });
    expect(passwordChange.status()).toBe(204);
    const profile = await page.request.patch("/api/me", { data: { locale } });
    expect(profile.status()).toBe(200);
    const credential = await page.request.post("/api/me/credentials", {
      data: {
        provider: "anthropic",
        label: "Browser fixture " + locale,
        key: "invented-key",
        priority: 100,
        tier_models: { "text.strong": "sample", "text.fast": "sample" },
      } satisfies Schema["CredentialCreate"],
    });
    expect(credential.status()).toBe(201);
    fixtureCredential = ((await credential.json()) as { id: string }).id;
    const created = await page.request.post("/api/projects", {
      data: {
        name: "堤岸的回信",
        writing_language: "zh-CN",
      } satisfies Schema["ProjectCreate"],
    });
    expect(created.status()).toBe(201);
    const project = (await created.json()) as Schema["ProjectOutput"];
    fixtureProject = project.id;
    const route = `/p/${project.id}`;
    const api = `/api/projects/${project.id}`;
    await page.setViewportSize({ width: 1366, height: 768 });
    await page.goto(route);
    const importOutline = page.getByRole("button", {
      name: common.codes.ToolCode.import_outline,
      exact: true,
    });
    await expect(importOutline).toBeVisible();
    await activate(importOutline);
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
    await page.goBack();
    await expect(
      page.getByRole("textbox", { name: labels.pasteOutline }),
    ).toHaveValue(pasted);
    await capture(page, locale, "paste-back");
    await page.goForward();
    await activate(page.getByRole("button", { name: labels.startAgain }));
    await expect(
      page.getByRole("textbox", { name: labels.pasteOutline }),
    ).toHaveValue(pasted);
    await capture(page, locale, "paste-repeat");
    await page.goBack();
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
    const approve = page
      .getByRole("dialog")
      .getByRole("button", { name: labels.adopt, exact: true });
    await expect(approve).not.toHaveAttribute("aria-disabled", "true");
    await activate(approve);
    const response = await adoptionResponse;
    expect(response.status()).toBe(201);
    const adoption = (await response.json()) as Schema["AdoptionOutput"];
    await expect(
      page.getByText("巡夜人添了一小勺油，等最后一班船靠岸。", { exact: true }),
    ).toBeVisible();
    await capture(page, locale, "written-option");
    const first = adoption.nodes[0];
    expect(first?.title).toBe("河堤来信");
    if (!first) throw new Error("No node was adopted");
    const id = first.id;
    await page.goto(`${route}?node=${id}`);
    const body = page.getByLabel(locale === "en" ? "Body" : "内容", {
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
    let lostReport: Schema["UndoReport"] | undefined;
    if (locale === "en") {
      await page.route(
        `**/assist/adoptions/${adoption.adoption.id}/undo`,
        async (route) => {
          const applied = await route.fetch();
          expect(applied.ok()).toBe(true);
          lostReport = (await applied.json()) as Schema["UndoReport"];
          await route.abort();
        },
      );
    }
    const undone =
      locale === "zh-CN"
        ? page.waitForResponse(
            (reply) =>
              reply.url().endsWith("/undo") &&
              reply.request().method() === "POST",
          )
        : undefined;
    const confirmUndo = dialog.getByRole("button", {
      name: labels.undoRest,
      exact: true,
    });
    await expect(confirmUndo).not.toHaveAttribute("aria-disabled", "true");
    await activate(confirmUndo);
    const undo = await undone;
    if (undo) expect(undo.ok()).toBe(true);
    await expect(
      page.getByText(labels.adoptionUndone, { exact: true }).last(),
    ).toBeVisible();
    await expect(dialog).toHaveCount(0);
    const report = undo
      ? ((await undo.json()) as Schema["UndoReport"])
      : lostReport;
    if (!report) throw new Error("The undo did not return a report");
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
      const add = async (
        title: string,
        state: Schema["State"] = "rough",
        parent_id?: string,
      ) => {
        const response = await page.request.post(api + "/outline/nodes", {
          data: {
            title,
            state,
            parent_id,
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
      const titleOnly = page.getByRole("textbox", {
        name: labels.draftNodeBody.replace("{{title}}", "对岸的回音"),
      });
      await expect(titleOnly).toHaveAttribute("placeholder", labels.titleOnly);
      await expect(titleOnly).toHaveValue("");
      await page
        .getByRole("textbox", {
          name: labels.draftNodeBody.replace("{{title}}", "灯光照在绳上"),
        })
        .fill("巡夜人把灯放得更低，水上那段绳影终于连到了对岸。");
      await capture(page, locale, "bridge-draft");
      const choose = (title: string) =>
        activate(page.getByRole("button", { name: title, exact: true }));
      await page
        .getByText(labels.draftNodeDetails, { exact: true })
        .first()
        .click();
      await choose(labels.removeDraftNode);
      const removal = page.getByRole("dialog", {
        name: labels.removeDraftNode,
      });
      await expect(removal).toBeVisible();
      await capture(page, locale, "remove-node-count");
      await activate(
        removal.getByRole("button", {
          name: labels.removeDraftNode,
          exact: true,
        }),
      );
      await expect(removal).toHaveCount(0);
      await capture(page, locale, "restore-node-action");
      await choose(labels.restoreDraftNode.replace("{{title}}", "系紧的引绳"));
      const optionBody = page.getByRole("textbox", {
        name: labels.draftNodeBody.replace("{{title}}", "灯光照在绳上"),
      });
      await choose("换一处靠岸");
      await optionBody.fill("她在石柱上系好标记，回到堤脚等船。");
      await choose("用引绳过河");
      await choose(labels.adopt);
      const concurrent = page
        .getByRole("dialog")
        .getByRole("button", { name: labels.adopt, exact: true });
      await expect(concurrent).not.toHaveAttribute("aria-disabled", "true");

      async function adoptFromApi(
        runId: string,
        title: string,
        state: Schema["State"],
      ) {
        const detailUrl = `${api}/assist/runs/${runId}`;
        await expect
          .poll(async () => {
            const detail = await page.request.get(detailUrl);
            return ((await detail.json()) as Schema["RunDetail"]).status;
          })
          .toBe("succeeded");
        const detail = (await (
          await page.request.get(detailUrl)
        ).json()) as Schema["RunDetail"];
        const item = detail.items.find(
          (item) => item.content.title === "用引绳过河",
        );
        if (!item)
          throw new Error("The scripted bridge has no selected option");
        const response = await page.request.post(
          `${detailUrl}/items/${item.id}/adopt`,
          {
            data: {
              accept_changes: false,
              fix_anchor: false,
              nodes: [
                {
                  title,
                  state,
                  pinned: false,
                  body: "堤脚的石柱留下了一道新的刻痕。",
                },
              ],
            } satisfies Schema["Adoption"],
          },
        );
        expect(response.status()).toBe(201);
        return (await response.json()) as Schema["AdoptionOutput"];
      }

      const earlier = await adoptFromApi(
        bridgeRun.id,
        "石柱上是谁刻的记号",
        "open",
      );
      await activate(concurrent);
      await expect(page.getByText(labels.adoptedOtherText)).toBeVisible();
      await capture(page, locale, "adopted-elsewhere");
      await choose(labels.sendIdea);
      await expect(
        page.getByRole("textbox", { name: labels.ideaText }),
      ).toHaveValue(/灯光照在绳上/u);
      await capture(page, locale, "adopted-elsewhere-idea");
      await page.keyboard.press("Escape");

      const second = await page.request.post(api + "/assist/runs", {
        data: {
          tool: "bridge",
          anchor: { after_id: left.id, before_id: right.id },
          input: {},
        },
      });
      expect(second.status()).toBe(202);
      await adoptFromApi(
        ((await second.json()) as Schema["RunOutput"]).id,
        "潮痕旁的绳结",
        "rough",
      );
      await page.goto(
        `${route}?help=adoptions&adoption=${earlier.adoption.id}`,
      );
      await expect(
        page.getByRole("button", { name: labels.undoOpenLater }),
      ).toBeVisible();
      await capture(page, locale, "undo-later-first");
      await choose(labels.undoAnyway);
      const earlierDialog = page.getByRole("dialog");
      await expect(
        earlierDialog.getByText(
          labels.undoOnceNoGap.replace("{{title}}", gap.title),
        ),
      ).toBeVisible();
      await expect(earlierDialog.getByText(labels.undoGapStays)).toHaveCount(0);
      await capture(page, locale, "undo-only-once");
      const earlierConfirm = earlierDialog.getByRole("button", {
        name: labels.undoAnyway,
        exact: true,
      });
      await expect(earlierConfirm).not.toHaveAttribute("aria-disabled", "true");
      await activate(earlierConfirm);
      await expect(
        page.getByText(
          labels.undoGapDidNotReturn.replace("{{title}}", gap.title),
        ),
      ).toBeVisible();
      await expect(
        page.getByRole("button", { name: labels.undoOpenLater }),
      ).toHaveCount(0);
      await capture(page, locale, "earlier-undo-result");

      expect(
        (
          await page.request.delete(
            `${api}/outline/nodes/${left.id}?revision=${left.revision}`,
          )
        ).status(),
      ).toBe(204);
      await page.goto(bridgePage);
      await choose("换一处靠岸");
      await expect(optionBody).toHaveValue(
        "她在石柱上系好标记，回到堤脚等船。",
      );
      await expect(page.getByText(labels.placeUnavailable)).toBeVisible();
      await capture(page, locale, "missing-place");
      await choose(labels.sendIdea);
      await expect(
        page.getByRole("textbox", { name: labels.ideaText }),
      ).toHaveValue(/回到堤脚等船/u);
      await capture(page, locale, "missing-place-idea");
      await page.keyboard.press("Escape");

      const chapter = await add("潮水涨起来");
      const questionNode = await add("潮水会淹到哪里", "open", chapter.id);
      const scene = await page.request.post(api + "/scenes", {
        data: {
          title: "看着水位升高",
          outline_node_ids: [questionNode.id],
        } satisfies Schema["SceneCreate"],
      });
      expect(scene.status()).toBe(201);
      const question = await page.request.post(api + "/assist/runs", {
        data: {
          tool: "free_question",
          anchor: { node_id: questionNode.id },
          input: {
            question: "Ferry question for the fixture",
            want_options: true,
          },
        },
      });
      expect(question.status()).toBe(202);
      await page.goto(
        `${route}?node=${questionNode.id}&run=${((await question.json()) as Schema["RunOutput"]).id}`,
      );
      const beforeGap = labels.insertBefore.replace(
        "{{title}}",
        questionNode.title,
      );
      await expect(page.getByText(beforeGap, { exact: false })).toBeVisible();
      await page.getByRole("checkbox", { name: labels.fixAnchor }).check();
      await choose(labels.adopt);
      await expect(
        page.getByRole("dialog").getByText(labels.confirmFixAnchor),
      ).toBeVisible();
      await capture(page, locale, "confirm-settled-anchor");
      await page.keyboard.press("Escape");
      await page.getByRole("checkbox", { name: labels.fixAnchor }).uncheck();
      await choose(labels.adopt);
      const placementDialog = page.getByRole("dialog");
      await expect(
        placementDialog.getByText(beforeGap, { exact: false }),
      ).toBeVisible();
      await capture(page, locale, "linked-gap-placement");
      const confirmation = placementDialog.getByRole("button", {
        name: labels.adopt,
        exact: true,
      });
      await expect(confirmation).not.toHaveAttribute("aria-disabled", "true");
      const [response] = await Promise.all([
        page.waitForResponse(
          (response) =>
            response.request().method() === "POST" &&
            response.url().endsWith("/adopt"),
        ),
        activate(confirmation),
      ]);
      expect(response.status()).toBe(201);
      const adoption = (await response.json()) as Schema["AdoptionOutput"];
      const gapResponse = await page.request.get(
        `${api}/outline/nodes/${questionNode.id}`,
      );
      expect(gapResponse.status()).toBe(200);
      const keptGap = (await gapResponse.json()) as Schema["NodeDetail"];
      if (keptGap.position == null)
        throw new Error("The linked gap was moved.");
      expect(keptGap.parent_id).toBe(chapter.id);
      expect(adoption.nodes[0]?.parent_id).toBe(chapter.id);
      expect(adoption.nodes[0]?.position).toBeLessThan(keptGap.position);
    }
  });
}
