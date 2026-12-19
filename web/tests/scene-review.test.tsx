// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { I18nextProvider } from "react-i18next";
import { expect, it, vi } from "vitest";
import {
  filterFindings,
  quoteSegments,
  reviewParagraphs,
} from "../src/features/scenes/review-data";
import type { Finding, ReviewRun } from "../src/features/scenes/review-data";
import { ReviewResult } from "../src/features/scenes/ReviewResult";
import { SceneRunCost } from "../src/features/scenes/SceneRunPreview";
import { initializeI18n } from "../src/locales/i18n";
import "../src/features/scenes/scenes.route";
import {
  error,
  mockProject,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

const source = "🔔ＡＢ船工开门，后来吹熄油灯。\r\n\r\n他把木桨收到了棚下。";
function finding(
  position: number,
  quote: string,
  severity: string,
  state = "open",
): Finding {
  const utf16_start = source.indexOf(quote);
  const utf16_end = utf16_start + quote.length;
  return {
    id: `finding-${position}`,
    position,
    quote,
    severity,
    state,
    kind: "cause",
    paragraph: position === 3 ? 2 : 1,
    utf16_start,
    utf16_end,
    start: Array.from(source.slice(0, utf16_start)).length,
    end: Array.from(source.slice(0, utf16_end)).length,
    reviewer: "logic",
    agreement: "single",
    chosen: false,
    working: false,
    note: "Give the ferryman a reason to open the door.",
    basis: "The reason is missing.",
    ambiguous: false,
    refs: [],
  };
}

const findings = [
  finding(1, "ＡＢ船工开门", "hard"),
  finding(2, "吹熄油灯", "soft"),
  finding(3, "木桨收到了棚下", "minor", "fixed"),
];

const run: ReviewRun = {
  id: "review",
  scene_id: "scene",
  version_id: "version",
  action_id: "action",
  status: "succeeded",
  outcome: "findings",
  step: null,
  erased_at: null,
  error_code: null,
  created_at: "2026-01-01T00:00:00Z",
  finished_at: "2026-01-01T00:00:01Z",
  counts: { returned: 3, kept: 3, ignored: 0, fixed: 1 },
  cost_usd: "0.004",
  known_cost_usd: "0.004",
  unknown_cost_calls: 0,
  unsettled_calls: 0,
  findings,
  manifest: {},
  options: {},
  independence: "single",
  prompt_versions: {},
  offset_unit: "unicode_code_point",
  browser_offset_unit: "utf16_code_unit",
};

useTestServer();

function reviewRoute(result: ReviewRun, refusal?: { run_id?: string }) {
  mockProject();
  const endpoint = url(`/api/projects/${project.id}/scenes`);
  const scene = {
    id: "scene",
    title: "Ferry",
    narrative_pos: 1,
    revision: 1,
    status: "draft",
    chosen_version_id: "version",
    chosen_unfinished: false,
    draft_differs: false,
    brief: { schema_version: 1, notes: "", reveals: "" },
    cast: [],
    outline_node_ids: [],
  };
  const version = {
    id: "version",
    format: "prose",
    version_number: 1,
    char_count: Array.from(source).length,
  };
  server.use(
    http.get(url(`/api/projects/${project.id}/settings`), () =>
      HttpResponse.json({ rigour: { logic: "medium", setting: "medium" } }),
    ),
    http.get(endpoint, () => HttpResponse.json([scene])),
    http.get(endpoint + "/scene", () => HttpResponse.json(scene)),
    http.get(endpoint + "/scene/versions", () => HttpResponse.json([version])),
    http.get(endpoint + "/scene/versions/version", () =>
      HttpResponse.json({
        ...version,
        content: { text: source },
      }),
    ),
    http.get(endpoint + "/scene/draft", () =>
      HttpResponse.json({ text: "", revision: 1 }),
    ),
    http.get(url(`/api/projects/${project.id}/outline/nodes`), () =>
      HttpResponse.json({ tree: [], unplaced: [] }),
    ),
    http.get(endpoint + "/scene/reviews", () =>
      HttpResponse.json({ items: [], next_offset: null }),
    ),
    http.post(endpoint + "/scene/reviews/preview", () =>
      HttpResponse.json({
        available: true,
        usable_model: true,
        text_characters: 31,
        cut_details: [],
        blocks: [],
        long_text_warning: false,
        expected_low_usd: null,
        expected_high_usd: null,
        ceiling_usd: "0.02",
      }),
    ),
    http.post(endpoint + "/scene/reviews", () =>
      error(409, "revision_conflict", "Revision changed.", refusal),
    ),
    http.get(url(`/api/projects/${project.id}/reviews/review`), () =>
      HttpResponse.json(result),
    ),
  );
  return `/p/${project.id}/scenes/scene?view=review`;
}

it("uses checked UTF-16 spans after an emoji, keeps full-width forms, and marks several quotes in one paragraph", () => {
  const paragraphs = reviewParagraphs(source);
  expect(paragraphs.map(({ text }) => text)).toEqual([
    "🔔ＡＢ船工开门，后来吹熄油灯。",
    "他把木桨收到了棚下。",
  ]);
  const [first, second] = paragraphs;
  expect(
    quoteSegments(first!.text, first!.start, findings).map(
      ({ text, marks }) => [text, marks.map(({ position }) => position)],
    ),
  ).toEqual([
    ["🔔", []],
    ["ＡＢ船工开门", [1]],
    ["，后来", []],
    ["吹熄油灯", [2]],
    ["。", []],
  ]);
  expect(
    quoteSegments(second!.text, second!.start, findings)
      .filter(({ marks }) => marks.length)
      .map(({ text }) => text),
  ).toEqual(["木桨收到了棚下"]);
  const ignored = findings.map((finding) => ({ ...finding, state: "ignored" }));
  expect(quoteSegments(first!.text, first!.start, ignored)).toEqual([
    { start: 0, text: first!.text, marks: [] },
  ]);
});

it("folds only lower severities at low rigour and excludes ignored findings unless requested", () => {
  expect(filterFindings(findings, "all", true, false)).toEqual({
    folded: 2,
    findings: [findings[0]],
  });
  const ignored = { ...findings[1]!, state: "ignored" };
  expect(filterFindings([ignored], "soft", false, false).findings).toEqual([]);
  expect(filterFindings([ignored], "soft", false, true).findings).toEqual([
    ignored,
  ]);
});

it("groups findings, expands fixed notes, undoes ignoring, and passes the note to the rule form", async () => {
  const user = userEvent.setup();
  const rule = vi.fn();
  function Result() {
    const [rows, setRows] = useState(findings);
    return (
      <ReviewResult
        run={{ ...run, findings: rows }}
        text={source}
        previous
        version="Version 2"
        language="zh-CN"
        rigour="low"
        updating={false}
        rule={rule}
        revise={() => {}}
        change={async ({ id }, state) => {
          setRows((rows) =>
            rows.map((row) => (row.id === id ? { ...row, state } : row)),
          );
          return true;
        }}
      />
    );
  }
  render(
    <I18nextProvider i18n={await initializeI18n("en")}>
      <Result />
    </I18nextProvider>,
  );
  expect(screen.getByText(/about an earlier version/u)).toBeVisible();
  expect(screen.getByText("2 lower-severity findings folded.")).toBeVisible();
  expect(screen.getAllByRole("article")).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Show all" }));
  expect(screen.getAllByRole("article")).toHaveLength(2);
  await user.click(screen.getByText("Fixed · 1"));
  expect(screen.getAllByRole("article")).toHaveLength(3);
  await user.click(screen.getByRole("button", { name: "Reopen" }));
  expect(screen.queryByText("Fixed · 1")).not.toBeInTheDocument();
  const first = screen.getAllByRole("article")[0]!;
  await user.click(within(first).getByRole("button", { name: "Mark fixed" }));
  expect(screen.getByText("Fixed · 1")).toBeVisible();
  await user.click(screen.getByText("Fixed · 1"));
  await user.click(screen.getByRole("button", { name: "Reopen" }));

  await user.click(
    within(screen.getAllByRole("article")[0]!).getByRole("button", {
      name: "Ignore",
    }),
  );
  expect(
    screen.queryByRole("button", { name: /Finding 1,/u }),
  ).not.toBeInTheDocument();
  await user.click(
    screen.getByRole("button", { name: "Never raise this kind again" }),
  );
  expect(rule).toHaveBeenCalledWith(
    expect.objectContaining({
      quote: "ＡＢ船工开门",
      note: findings[0]!.note,
    }),
  );
  await user.click(screen.getByRole("button", { name: "Undo" }));
  expect(screen.getByRole("button", { name: /Finding 1,/u })).toBeVisible();
});

it("keeps the known sum, unknown count and running calls visible together", async () => {
  render(
    <I18nextProvider i18n={await initializeI18n("en")}>
      <div>
        <SceneRunCost
          total
          known_cost_usd="0.004"
          unknown_cost_calls={2}
          unsettled_calls={1}
        />
      </div>
    </I18nextProvider>,
  );
  expect(
    screen.getByText(/Known cost 0\.004 USD, plus 2 calls with unknown cost/u),
  ).toBeVisible();
  expect(screen.getByText(/1 call in progress, cost pending/u)).toBeVisible();
});

it("shows the stored counts and no quotes for an erased result", async () => {
  const path = reviewRoute({
    ...run,
    erased_at: run.finished_at,
    findings: [],
  });
  await renderWithProviders({ path: path + "&run=review" });
  expect(await screen.findByText("Content erased")).toBeVisible();
  expect(screen.getByText(/model returned 3/u)).toBeVisible();
  expect(
    screen.queryByRole("region", { name: "Reviewed text" }),
  ).not.toBeInTheDocument();
});

it("shows the actual cost of an unusable result", async () => {
  const path = reviewRoute({
    ...run,
    status: "failed",
    outcome: "unusable",
    findings: [],
  });
  await renderWithProviders({ path: path + "&run=review" });
  expect(
    await screen.findByRole("heading", { name: "Review result unusable" }),
  ).toBeVisible();
  expect(screen.getByText(/Known cost 0\.004 USD/u)).toBeVisible();
  expect(screen.queryByText(/\bfree\b/iu)).not.toBeInTheDocument();
});

it.each([true, false])(
  "distinguishes an active conflict from a draft conflict (active %s)",
  async (active) => {
    const path = reviewRoute(
      { ...run, status: "running", outcome: null },
      active ? { run_id: "review" } : {},
    );
    await renderWithProviders({ path });
    await userEvent.click(
      await screen.findByRole("button", { name: "Start review" }),
    );
    if (active) {
      expect(
        await screen.findByRole("button", { name: "Stop review" }),
      ).toBeVisible();
      expect(
        screen.queryByRole("button", { name: "Start review" }),
      ).not.toBeInTheDocument();
    } else {
      expect(await screen.findByText("Revision changed.")).toBeVisible();
      expect(screen.getByRole("combobox")).toHaveValue("version");
      expect(
        screen.getByRole("link", { name: "Open the working draft" }),
      ).toBeVisible();
    }
  },
);
