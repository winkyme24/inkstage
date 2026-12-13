// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/usage/usage.route";
import {
  accessible,
  account,
  error,
  meta,
  mockSignedIn,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

type Schemas = components["schemas"];
const base = "/api/me/usage";
const path = "/me/usage";
const created = "2026-02-04T11:30:00Z";
const longModel = "workspace/long-context-extended-release-2026-02-04-preview";
const complete = {
  cost_usd: "0.000000001",
  known_cost_usd: "0.000000001",
  unknown_cost_calls: 0,
  unsettled_calls: 0,
  call_count: 1,
};
const mixed = {
  cost_usd: null,
  known_cost_usd: "123456789.000000001",
  unknown_cost_calls: 2,
  unsettled_calls: 0,
  call_count: 3,
};
const action = {
  ...mixed,
  id: "00000000-0000-4000-8000-000000000002",
  project_id: null,
  type: "assist.bridge",
  status: "succeeded",
  created_at: created,
  finished_at: created,
} satisfies Schemas["UsageAction"];
const partial = {
  id: "00000000-0000-4000-8000-000000000006",
  action_id: action.id,
  project_id: null,
  provider: "anthropic",
  model: "sample-first",
  credential_id: "00000000-0000-4000-8000-000000000008",
  credential_label: "Retired sample",
  role: null,
  streamed: false,
  attempt: 2,
  status: "ok",
  error_class: null,
  latency_ms: 142,
  created_at: created,
  provider_request_id: null,
  token_reasoning: null,
  cost_usd: null,
  usage_reported: true,
  usage: [
    {
      unit: "token_in",
      quantity: 5000,
      unit_price_per_million: "0.0002",
      cost_usd: "0.000000001",
    },
    {
      unit: "token_out",
      quantity: 2,
      unit_price_per_million: null,
      cost_usd: null,
    },
  ],
} satisfies Schemas["UsageCall"];
const unreported = {
  ...partial,
  id: "00000000-0000-4000-8000-000000000007",
  model: "sample-second",
  attempt: 1,
  status: "error",
  usage_reported: false,
  usage: [],
} satisfies Schemas["UsageCall"];

function monthly(month: string, withCalls: boolean): Schemas["MonthlyUsage"] {
  return withCalls
    ? {
        month,
        known_cost_usd: mixed.known_cost_usd,
        unknown_cost_calls: mixed.unknown_cost_calls,
        unsettled_calls: mixed.unsettled_calls,
        credentials: [
          {
            ...mixed,
            credential_id: partial.credential_id,
            label: "Retired sample",
          },
        ],
        models: [
          {
            ...mixed,
            cost_usd: null,
            known_cost_usd: "0",
            provider: "anthropic",
            model: longModel,
          },
          { ...complete, provider: "openai", model: longModel },
        ],
      }
    : {
        month,
        known_cost_usd: "0",
        unknown_cost_calls: 0,
        unsettled_calls: 0,
        credentials: [],
        models: [],
      };
}

function report(month = new Date().toISOString().slice(0, 7)) {
  return http.get(url(base + "/summary"), ({ request }) => {
    const selected = new URL(request.url).searchParams.get("month") ?? "";
    return HttpResponse.json<Schemas["MonthlyUsage"]>(
      monthly(selected, month === selected),
    );
  });
}

function history(rows: Schemas["UsageAction"][]) {
  return http.get(url(base + "/actions"), () =>
    HttpResponse.json<Schemas["UsageAction"][]>(rows),
  );
}

useTestServer();
afterEach(() => vi.useRealTimers());

describe("usage", () => {
  it.each(["en", "zh-CN"] as const)(
    "shows an open call in history and details in %s",
    async (locale) => {
      mockSignedIn({ ...account, locale });
      const running: Schemas["UsageAction"] = {
        ...action,
        status: "running",
        finished_at: null,
        call_count: 1,
        known_cost_usd: "0",
        unknown_cost_calls: 0,
        unsettled_calls: 1,
      };
      server.use(
        report(),
        history([running]),
        http.get(url(base + "/actions/" + running.id), () =>
          HttpResponse.json<Schemas["UsageActionDetail"]>({
            ...running,
            calls: [
              {
                id: partial.id,
                status: "pending",
                attempt: 1,
                provider: "anthropic",
                model: "sample-model",
                credential_id: partial.credential_id,
                credential_label: "Sample key",
                created_at: created,
              },
            ],
          }),
        ),
      );
      await renderWithProviders({ path });
      const phrase =
        locale === "en"
          ? "1 call in progress, cost pending"
          : "进行中 1 次，费用待结算";
      const row = await screen.findByText(phrase, { exact: false });
      await userEvent.click(row.closest("summary")!);
      const attempts = await screen.findByRole("table", {
        name: locale === "en" ? "Call attempts" : "调用明细",
      });
      expect(within(attempts).getByText("sample-model")).toBeVisible();
      expect(within(attempts).getByText("Sample key")).toBeVisible();
      expect(within(attempts).getByText(phrase)).toBeVisible();
    },
  );

  it("shows the official price date in Chinese", async () => {
    mockSignedIn({ ...account, locale: "zh-CN" });
    server.use(
      report(),
      history([]),
      http.get(url("/api/meta"), () =>
        HttpResponse.json({ ...meta, official_prices_as_of: "2026-12-13" }),
      ),
    );
    await renderWithProviders({ path });
    expect(
      await screen.findByText(
        "默认估算按 2026-12-13 的官方定价计算。超长提示词、在服务商项目中选用 Fast 模式或使用区域端点，可能产生更高费用。以服务商账单为准。",
      ),
    ).toBeVisible();
  });

  it("shows loading and then empty states", async () => {
    mockSignedIn();
    let finishLoading = () => {};
    const loaded = new Promise<void>((resolve) => {
      finishLoading = resolve;
    });
    server.use(
      http.get(url(base + "/summary"), async () => {
        await loaded;
        return HttpResponse.json<Schemas["MonthlyUsage"]>(
          monthly("2026-02", false),
        );
      }),
      history([]),
    );
    await renderWithProviders({ path });
    await screen.findByRole("heading", { name: "Usage" });
    expect(screen.getAllByText("Loading…")[0]).toBeVisible();
    finishLoading();
    expect(
      await screen.findByRole("heading", { name: "No actions yet" }),
    ).toBeVisible();
    expect(await screen.findAllByText("No calls for this month.")).toHaveLength(
      2,
    );
    await accessible();
  });

  it.each(["en", "zh-CN"] as const)(
    "preserves amounts, labels and attempt order in %s",
    async (locale) => {
      mockSignedIn({ ...account, locale });
      server.use(
        report(),
        history([action]),
        http.get(url(base + "/actions/" + action.id), () =>
          HttpResponse.json<Schemas["UsageActionDetail"]>({
            ...action,
            calls: [partial, unreported],
          }),
        ),
      );
      const user = userEvent.setup();
      const en = locale === "en";
      await renderWithProviders({ path });
      expect(
        await screen.findByRole("heading", { name: en ? "Usage" : "用量" }),
      ).toBeVisible();
      const model = await screen.findByRole("table", {
        name: en ? "By model" : "按模型",
      });
      expect(
        within(model).getByRole("columnheader", {
          name: en ? "This month's cost" : "本月费用",
        }),
      ).toBeVisible();
      const historyRegion = screen.getByRole("region", {
        name: en ? "Action history" : "操作记录",
      });
      expect(
        within(historyRegion).getByText(en ? "All months" : "全部月份"),
      ).toBeVisible();
      expect(
        within(historyRegion).getByText(en ? "Local time" : "本地时间"),
      ).toBeVisible();
      expect(
        within(model)
          .getAllByRole("rowheader")
          .map((cell) => cell.textContent),
      ).toEqual([`Anthropic · ${longModel}`, `OpenAI · ${longModel}`]);
      expect(
        within(model).getByText(
          en ? "Cost unknown for 2 calls" : "2 次调用费用未知",
        ),
      ).toBeVisible();
      expect(within(model).queryByText("$0")).toBeNull();
      expect(
        within(model).getByText(
          en ? "Known cost $0.000000001" : "已知费用 $0.000000001",
          { exact: true },
        ),
      ).toBeVisible();
      expect(
        screen.getByText(
          en
            ? "UTC months start at 08:00 on the first in China."
            : "按 UTC 计月，每月 1 日北京时间 08:00 起算。",
        ),
      ).toBeVisible();
      expect(screen.getAllByText(/\$123456789\.000000001/)).toHaveLength(3);
      const toggle = screen
        .getByText(en ? "Bridge" : "接续")
        .closest("summary")!;
      toggle.focus();
      await user.click(toggle);
      expect(toggle).toHaveFocus();
      const attempts = await screen.findByRole("table", {
        name: en ? "Call attempts" : "调用明细",
      });
      expect(
        within(attempts)
          .getAllByRole("rowheader")
          .map((cell) => cell.textContent),
      ).toEqual(["Anthropic · sample-first", "Anthropic · sample-second"]);
      expect(within(attempts).getAllByText("Retired sample")).toHaveLength(2);
      expect(
        within(attempts).getByText(en ? "Partly known cost" : "部分费用已知"),
      ).toBeVisible();
      expect(
        within(attempts).getByText(en ? "Not reported" : "未报告"),
      ).toBeVisible();
      expect(
        within(attempts).getByText(en ? "Cost unknown" : "费用未知"),
      ).toBeVisible();
      expect(within(attempts).getByText("$0.000000001")).toBeVisible();
      expect(
        within(attempts).getByText(
          en ? "No price for Output tokens" : "输出词元未定价",
        ),
      ).toBeVisible();
      await accessible();
      await user.click(toggle);
      expect(
        screen.queryByRole("table", {
          name: en ? "Call attempts" : "调用明细",
        }),
      ).toBeNull();
    },
  );

  it("changes month without moving the action list and pages in server order", async () => {
    vi.setSystemTime(new Date("2026-01-15T12:00:00Z"));
    mockSignedIn();
    const offsets: string[] = [];
    server.use(
      report("2025-12"),
      http.get(url(base + "/actions"), ({ request }) => {
        const offset = new URL(request.url).searchParams.get("offset")!;
        offsets.push(offset);
        return HttpResponse.json<Schemas["UsageAction"][]>(
          offset === "0"
            ? Array.from({ length: 26 }, (_, i) => ({
                ...action,
                id: String(i),
              }))
            : [{ ...action, type: "playground" }],
        );
      }),
    );
    const user = userEvent.setup();
    await renderWithProviders({ path });
    expect(await screen.findByText("January 2026")).toBeVisible();
    expect(await screen.findByText("Known cost $0")).toBeVisible();
    expect(screen.queryByRole("spinbutton")).toBeNull();
    screen.getByRole("button", { name: "Previous month" }).focus();
    await user.keyboard("{Enter}");
    expect(screen.getByText("December 2025")).toBeVisible();
    expect(screen.queryByText("Known cost $0")).toBeNull();
    expect(await screen.findByText("Retired sample")).toBeVisible();
    expect(screen.getAllByText("Bridge")).toHaveLength(25);
    expect(offsets).toEqual(["0"]);
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("Playground")).toBeVisible();
    expect(offsets).toEqual(["0", "25"]);
    expect(screen.getByText("Retired sample")).toBeVisible();
    expect(screen.getByText("Page 2")).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Previous page" }));
    expect(await screen.findAllByText("Bridge")).toHaveLength(25);
    await user.click(screen.getByRole("button", { name: "Next month" }));
    expect(screen.getByText("January 2026")).toBeVisible();
    expect(await screen.findByText("Known cost $0")).toBeVisible();
    expect(screen.queryByText("Retired sample")).toBeNull();
    expect(screen.getAllByText("Bridge")).toHaveLength(25);
  });

  it("retries failed regions while keeping a deep-linked action outside the page", async () => {
    mockSignedIn();
    server.use(
      report(""),
      history([]),
      http.get(url(base + "/actions/" + action.id), () =>
        HttpResponse.json<Schemas["UsageActionDetail"]>({
          ...action,
          calls: [],
        }),
      ),
    );
    server.use(
      http.get(
        url(base + "/summary"),
        () => error(503, "unexpected", "Monthly totals unavailable."),
        { once: true },
      ),
      http.get(
        url(base + "/actions/" + action.id),
        () => error(503, "unexpected", "Action detail unavailable."),
        { once: true },
      ),
    );
    const user = userEvent.setup();
    await renderWithProviders({ path: path + "/" + action.id });
    expect(
      await screen.findByText("Monthly totals unavailable."),
    ).toBeVisible();
    expect(await screen.findByText("Action detail unavailable.")).toBeVisible();
    expect(
      await screen.findByRole("heading", { name: "No actions yet" }),
    ).toBeVisible();
    await accessible();
    for (const retry of screen.getAllByRole("button", { name: "Try again" })) {
      await user.click(retry);
    }
    expect(await screen.findAllByText("No calls for this month.")).toHaveLength(
      2,
    );
    expect(
      await screen.findByText("No calls were made for this action."),
    ).toBeVisible();
  });
});
