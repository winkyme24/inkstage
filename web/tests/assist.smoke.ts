import { expect, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import type { components } from "../src/api/schema";
import outlineEn from "../src/locales/en/outline.json" with { type: "json" };
import outlineZh from "../src/locales/zh-CN/outline.json" with { type: "json" };
import { item, option, runDetail, tools } from "./support/assist";
import { test } from "./support/smoke";

type Schema = components["schemas"];
const screenshots = process.env.INKSTAGE_HELP_SCREENSHOTS;
let fixtureProject: string | undefined;
const sample = {
  en: {
    project: "The tide bells",
    first: "A ferry at the north pier",
    gap: "An answer in the fog",
    last: "The watch changes",
    firstBody:
      "At dusk the ferry reaches the north pier. A torn blue flag hangs above the mooring.",
    lastBody:
      "By the midnight watch, the old keeper has returned the bell to its hook.",
    help: "Help",
    history: "Run history",
    tools: "Tools",
    start: "Start",
    note: "Notes for the tool",
    instruction:
      "Keep the crossing short. Let the crew hear the bell before they see the keeper.",
    running: "Running",
    proposals: "1 node to write into the outline",
    bridge: "Bridge",
    body: "Body",
    findings: "The watch changes before the ferryman has time to cross.",
    chapter: "The midnight passage",
    unplaced: "The lantern keeper’s route",
    question: "Your question",
    questionText: "Who could have heard the bell from the far bank?",
    need: "What must be true?",
    needText: "The ferryman must recognize the danger from the sound alone.",
    keys: "Open model keys",
    record: "Record",
    recordFinding: "Record this finding",
    itemNote: "Note",
    cancel: "Cancel",
    erase: "Erase run",
    extraFindings: [
      "The keeper never sees the torn flag.",
      "The spare rope has no established source.",
    ],
    secondConflict: "The ferry must remain out of sight of the night patrol.",
  },
  "zh-CN": {
    project: "潮声里的灯",
    first: "北栈桥泊船",
    gap: "浓雾中的回应",
    last: "午夜交班",
    firstBody: "黄昏时，渡船贴着北栈桥靠岸。系缆柱上方挂着一面破了角的蓝旗。",
    lastBody:
      "午夜交班前，老守灯人把潮钟挂回了原处，候船室里的灯却一直没有亮。",
    help: "求助",
    history: "求助记录",
    tools: "求助工具",
    start: "开始求助",
    note: "补充说明",
    instruction: "过渡不要太长。先让船上的人听见钟，再见到守灯人。",
    running: "进行中",
    proposals: "将写入脉络的节点 · 1 个",
    bridge: "接续",
    body: "内容",
    findings: "午夜交班来得太早，渡船还没有足够时间横过港口。",
    chapter: "第二卷 · 北栈桥",
    unplaced: "守灯人绕行的路线",
    question: "你的问题",
    questionText: "对岸谁有可能听见这声潮钟？",
    need: "哪件事必须成立？",
    needText: "船夫必须只凭一声潮钟就察觉危险。",
    keys: "前往模型密钥",
    record: "记录",
    recordFinding: "记录这个问题",
    itemNote: "说明",
    cancel: "取消",
    erase: "抹去求助记录",
    extraFindings: [
      "守灯人始终没能看见那面破了角的旗。",
      "船上的备用绳索没有写明来处。",
    ],
    secondConflict: "渡船还必须避开在堤岸巡夜的人。",
  },
} as const;

const translatedOption: Schema["OptionContent"] = {
  title: "先闻潮钟",
  flavour: "surprise",
  nodes: [
    {
      title: "灯下的第二声钟",
      state: "rough",
      body: "雾从北堤漫上来时，守灯人敲了两下潮钟。船夫没有回声，只把船往蓝旗下面挪了半丈。",
      purpose: "给两场之间留一个听得见的转折。",
      entity_ids: [],
      entity_names: [],
    },
  ],
  holds_because: "涨潮会先盖住栈桥的石阶，敲钟是守灯人平日的示警方式。",
  draws_on: ["北栈桥上那面破了角的蓝旗。"],
  does: ["让船夫在见到守灯人前先得到信号。"],
  sets_up: ["之后可以有人用同一口钟发出假信号。"],
  costs: "钟响也会被刚到堤岸的巡夜人听见。",
  conflicts_with: ["如果东岸那口钟已经损坏，回应只能从北边传来。"],
};

async function shots(page: Page, locale: string, state: string) {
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
    await expect(await page.request.delete(path)).toBeOK();
  }
  const reset = await page.request.patch("/api/me", { data: { locale: "en" } });
  if (reset.status() !== 401) await expect(reset).toBeOK();
});

for (const locale of ["en", "zh-CN"] as const) {
  test(`reads help beside a real SQLite outline in ${locale}`, async ({
    page,
  }) => {
    test.setTimeout(180_000);
    const labels = sample[locale];
    const outline = locale === "en" ? outlineEn : outlineZh;
    const violations: string[] = [];
    page.on("console", (message) => {
      if (
        /content security policy|violates.+directive|refused to apply inline/iu.test(
          message.text(),
        )
      )
        violations.push(message.text());
    });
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
    const created = await page.request.post("/api/projects", {
      data: { name: labels.project, writing_language: locale },
    });
    await expect(created).toBeOK();
    const project = (await created.json()) as Schema["ProjectOutput"];
    fixtureProject = project.id;
    const url = "/p/" + project.id;
    const nodes = "/api/projects/" + project.id + "/outline/nodes";
    async function node(
      title: string,
      body: string | null,
      state: "fixed" | "open" | "rough",
      placement: {
        parent_id?: string;
        unplaced?: boolean;
        purpose?: string;
      } = {},
    ) {
      const response = await page.request.post(nodes, {
        data: { title, body, state, ...placement },
      });
      await expect(response).toBeOK();
      return (await response.json()) as Schema["NodeDetail"];
    }
    const chapter = await node(labels.chapter, null, "rough");
    const placement = { parent_id: chapter.id };
    const first = await node(labels.first, labels.firstBody, "fixed", {
      ...placement,
      purpose: labels.instruction,
    });
    const gap = await node(labels.gap, null, "open", placement);
    const last = await node(labels.last, labels.lastBody, "fixed", placement);
    await node(labels.unplaced, null, "rough", { unplaced: true });
    const runPath = "/api/projects/" + project.id + "/assist/runs";
    const realCatalogue = await page.request.get("/api/assist/tools");
    await expect(realCatalogue).toBeOK();
    const runId = "00000000-0000-4000-8000-000000000049";
    const findingId = "00000000-0000-4000-8000-000000000050";
    const primary = locale === "zh-CN" ? translatedOption : option;
    const alternative =
      locale === "zh-CN"
        ? ["绕过旧堤", "把旗送回来"]
        : ["Around the old wall", "Carry the flag home"];
    const anchor = {
      parent_id: chapter.id,
      after_id: first.id,
      before_id: last.id,
    };
    const result = runDetail(project.id, {
      id: runId,
      tool: "bridge",
      anchor,
      input: { note: labels.instruction },
      unknown_cost_calls: 0,
      items: [
        item(runId, {
          id: runId + "-a",
          content: {
            ...primary,
            title: alternative[0],
            flavour: "expected",
            conflicts_with: [],
          },
        }),
        item(runId, {
          content: {
            ...primary,
            conflicts_with: [...primary.conflicts_with, labels.secondConflict],
          },
        }),
        item(runId, {
          id: runId + "-c",
          content: { ...primary, title: alternative[1], flavour: "expected" },
        }),
      ],
    });
    const finding = runDetail(project.id, {
      id: findingId,
      tool: "stress_test",
      anchor,
      items: [
        item(findingId, {
          kind: "finding",
          content: {
            check: "logic",
            severity: "hard",
            problem: labels.findings,
            node_ids: [first.id, last.id],
            suggestion: labels.instruction,
          } satisfies Schema["FindingContent"],
        }),
        ...labels.extraFindings.map((problem, index) =>
          item(findingId, {
            id: findingId + "-" + index,
            kind: "finding",
            content: {
              check: index === 0 ? "knowledge" : "setting",
              severity: index === 0 ? "soft" : "minor",
              node_ids: [index === 0 ? last.id : gap.id],
              problem,
              suggestion: index === 0 ? labels.instruction : null,
            } satisfies Schema["FindingContent"],
          }),
        ),
      ],
    });
    const active = {
      ...result,
      status: "running",
      step: "generate",
      items: [],
      created_at: new Date().toISOString(),
    } satisfies Schema["RunDetail"];
    let sent = 0;
    let completed = false;
    let blockKeys = false;
    // Script only the assistance endpoints, keeping authentication, project data,
    // outline excerpts, hosting and SQLite on the real server.
    await page.route("**/api/assist/tools", (route) =>
      route.fulfill({
        json: tools.map((tool) => ({
          ...tool,
          ready: tool.tool === "ground_emotion" ? !blockKeys : tool.ready,
        })),
      }),
    );
    await page.route(
      "**/api/projects/" + project.id + "/assist/adoptions?**",
      (route) => route.fulfill({ json: [] }),
    );
    await page.route("**" + runPath + "**", async (route) => {
      const request = route.request();
      const runUrl = new URL(request.url());
      if (request.method() === "POST" && runUrl.pathname === runPath) {
        const body = request.postDataJSON() as Schema["RunCreate"];
        expect(body.tool).toBe("bridge");
        expect(body.anchor).toEqual(anchor);
        expect(body.input?.note).toBe(labels.instruction);
        sent += 1;
        await route.fulfill({ status: 202, json: active });
      } else if (runUrl.pathname === runPath + "/" + runId) {
        await route.fulfill({ json: completed ? result : active });
      } else if (runUrl.pathname === runPath + "/" + findingId) {
        await route.fulfill({ json: finding });
      } else if (runUrl.pathname === runPath) {
        const status = runUrl.searchParams.get("status");
        const current = {
          ...(completed ? result : active),
          anchor_title: labels.first,
        };
        const history = [current, { ...finding, anchor_title: labels.last }];
        await route.fulfill({
          json: status
            ? sent && current.status === status
              ? [current]
              : []
            : history,
        });
      } else await route.abort();
    });

    await page.goto(url + "?node=" + first.id);
    const row = (name: string) =>
      page.getByRole("treeitem", { name: new RegExp(name) });
    const choose = async (label: string) => {
      await page
        .getByRole("button", { name: outline.nodeActions, exact: true })
        .click();
      await page.getByRole("menuitem", { name: label }).click();
    };
    await choose(outline.stretchStart);
    await row(labels.last).click();
    await choose(outline.stretchEnd);
    const lastEdit = labels.lastBody + " · " + labels.first;
    await page
      .getByRole("textbox", { name: labels.body, exact: true })
      .fill(lastEdit);
    await page.getByRole("button", { name: labels.help, exact: true }).click();
    const menu = page.getByRole("group", { name: labels.tools });
    await expect(menu).toBeVisible();
    const savedNode = await page.request.get(nodes + "/" + last.id);
    expect(((await savedNode.json()) as Schema["NodeDetail"]).body).toBe(
      lastEdit,
    );
    await expect(page.getByText(labels.firstBody)).toBeVisible();
    await expect(
      page.getByRole("treeitem", { name: new RegExp(labels.first) }),
    ).toHaveAttribute("data-range", "start");
    await expect(
      page.getByRole("treeitem", { name: new RegExp(labels.gap) }),
    ).toHaveAttribute("data-range", "between");
    await expect(
      page.getByRole("treeitem", { name: new RegExp(labels.last) }),
    ).toHaveAttribute("data-range", "end");
    await shots(page, locale, "menu");
    await page.setViewportSize({ width: 1366, height: 768 });
    const bridge = menu.getByRole("button", {
      name: labels.bridge,
      exact: true,
    });
    await bridge.focus();
    await page.keyboard.press("Enter");
    await page.getByLabel(labels.note).fill(labels.instruction);
    await shots(page, locale, "start");
    await page.getByRole("button", { name: labels.start, exact: true }).click();
    await expect(
      page.getByRole("main").getByText(labels.running, { exact: true }),
    ).toBeVisible();
    await expect(page.getByRole("blockquote")).toHaveText(labels.instruction);
    await shots(page, locale, "running");
    await page.reload();
    await expect(
      page.getByRole("main").getByText(labels.running, { exact: true }),
    ).toBeVisible();
    completed = true;
    await expect(
      page.getByRole("heading", { name: labels.proposals }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: primary.title, exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByText(labels.secondConflict)).toBeVisible();
    await shots(page, locale, "options");
    await page
      .getByRole("button", { name: alternative[0], exact: true })
      .focus();
    await page.keyboard.press("Enter");
    await expect(
      page.getByRole("button", { name: alternative[0], exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByText(labels.secondConflict)).toHaveCount(0);
    await shots(page, locale, "options-no-conflict");
    await page.setViewportSize({ width: 1366, height: 768 });
    await page
      .getByRole("button", { name: alternative[1], exact: true })
      .click();
    await expect(
      page.getByRole("button", { name: alternative[1], exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await page
      .getByRole("button", { name: labels.history, exact: true })
      .click();
    await expect(page.getByRole("table")).toBeVisible();
    await shots(page, locale, "history");
    await page
      .getByRole("row")
      .filter({ hasText: labels.bridge })
      .getByRole("button", { name: labels.erase, exact: true })
      .click();
    const erase = page.getByRole("dialog", { name: labels.erase });
    await expect(erase).toBeVisible();
    await shots(page, locale, "erase-confirmation");
    await erase.getByRole("button", { name: labels.cancel }).click();
    await page.goto(url + "?run=" + findingId);
    await expect(page.getByText(labels.findings)).toBeVisible();
    for (const finding of labels.extraFindings)
      await expect(page.getByText(finding)).toBeVisible();
    await shots(page, locale, "findings");
    await page
      .getByRole("button", { name: labels.record, exact: true })
      .first()
      .click();
    const record = page.getByRole("dialog", { name: labels.recordFinding });
    await record
      .getByRole("textbox", { name: labels.itemNote })
      .fill(
        locale === "zh-CN"
          ? "等写到这次交班时再核对钟声。"
          : "Check the bell when writing the watch change.",
      );
    await shots(page, locale, "record-finding");
    await record.getByRole("button", { name: labels.cancel }).click();
    const starts = [
      {
        tool: "justify",
        node: true,
        label: labels.need,
        text: labels.needText,
      },
      {
        tool: "free_question",
        node: true,
        label: labels.question,
        text: labels.questionText,
      },
      {
        tool: "ground_emotion",
        node: true,
        label: labels.note,
        text: labels.instruction,
      },
      {
        tool: "flesh_out",
        node: true,
        label: labels.note,
        text: labels.instruction,
      },
      {
        tool: "stress_test",
        node: false,
        label: labels.note,
        text: labels.instruction,
      },
      {
        tool: "enrich_cast",
        node: false,
        label: labels.note,
        text: labels.instruction,
      },
      {
        tool: "arrange",
        node: false,
        label: labels.note,
        text: labels.instruction,
      },
    ];
    for (const start of starts) {
      const location = new URLSearchParams({ help: "start", tool: start.tool });
      if (start.node) location.set("node", first.id);
      await page.goto(url + "?" + location);
      await page.getByRole("textbox", { name: start.label }).fill(start.text);
      await shots(page, locale, "start-" + start.tool);
    }
    await page.goto(url + "?help=tools");
    await expect(page.getByRole("group", { name: labels.tools })).toBeVisible();
    await expect(
      page.getByRole("main").getByText(labels.project, { exact: true }),
    ).toBeVisible();
    await shots(page, locale, "menu-whole");
    blockKeys = true;
    await page.goto(
      url + "?node=" + first.id + "&help=start&tool=ground_emotion",
    );
    await expect(page.getByRole("link", { name: labels.keys })).toBeVisible();
    await shots(page, locale, "start-key-required");
    expect(sent).toBe(1);
    expect(violations).toEqual([]);
  });
}
