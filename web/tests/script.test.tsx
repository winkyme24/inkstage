// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/script/script.route";
import {
  accessible,
  error,
  mockProject,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

type Schema = components["schemas"];
const route = `/p/${project.id}/script`;
const path = `/api/projects/${project.id}`;
const output = `${path}/outputs/screenplay`;
const runs = `${path}/assist/runs`;
const settings = {
  form: "screenplay",
  schema_version: 1,
  author: "",
  synopsis: "",
  note: "",
  numerals: "chinese",
  starting_number: 1,
  missing_text: "placeholder",
  text_encoding: "utf-8",
  screenplay_kind: "series",
  allow_voice_over: false,
  adaptation_notes: "",
  episode_word: "集",
  scene_numbering: "continuous",
} satisfies Schema["ScreenplayLayoutSettings"];
const scene = (
  id: string,
  title: string,
  narrative_pos: number,
  chosen_version_id: string | null,
): Schema["SceneSummary"] => ({
  id,
  title,
  narrative_pos,
  revision: 1,
  status: "draft",
  chosen_version_id,
  chosen_unfinished: false,
  draft_differs: false,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  deleted_at: null,
});

function setup(
  scenes: Schema["SceneSummary"][],
  marks: Schema["LayoutMark"][] = [],
) {
  mockProject();
  server.use(
    http.get(url(output + "/layout"), () =>
      HttpResponse.json({
        settings,
        revision: 0,
        marks,
        layout_changes: [],
      } satisfies Schema["LayoutResponse"]),
    ),
    http.get(url(output + "/report"), () =>
      HttpResponse.json({
        characters: 0,
        missing_text: "placeholder",
        not_adapted: scenes
          .filter(
            ({ id }) =>
              !marks.some((mark) => mark.left_out && mark.scene_id === id),
          )
          .map(({ id }) => id),
      } satisfies Schema["OutputReport"]),
    ),
    http.get(url(path + "/scenes"), () => HttpResponse.json(scenes)),
    http.get(url(path + "/scenes/:id/adaptations/screenplay"), ({ params }) =>
      HttpResponse.json({
        prose_version_id: scenes.find(({ id }) => id === params.id)
          ?.chosen_version_id,
        status: "not_adapted",
        checked_explicitly: false,
        unfinished: false,
        draft_differs: false,
      } satisfies Schema["ScreenplayState"]),
    ),
    http.get(url(runs), () =>
      HttpResponse.json([] satisfies Schema["RunListEntry"][]),
    ),
  );
}

useTestServer();

it("shows an accessible empty screenplay and can retry a failed layout read", async () => {
  setup([]);
  server.use(
    http.get(
      url(output + "/layout"),
      () => error(503, "unexpected", "Layout not available"),
      { once: true },
    ),
  );
  await renderWithProviders({ path: route });
  expect(await screen.findByText("Layout not available")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(
    await screen.findByRole("heading", { name: "No scenes in reading order" }),
  ).toBeVisible();
  await accessible();
});

it("previews each scene and waits for the explicit budget choice", async () => {
  const rows = [
    scene("a", "Gate", 1, "prose-a"),
    scene("b", "Steps", 2, null),
    scene("c", "Pier", 3, "prose-c"),
    scene("d", "Road", 4, "prose-d"),
    scene("e", "Tower", 5, "prose-e"),
  ];
  setup(rows, [{ scene_id: "c", left_out: true }]);
  const submissions: Schema["RunCreate"][] = [];
  server.use(
    http.get(url(path + "/scenes/:id/versions/:version"), () =>
      HttpResponse.json({ content: { text: "The bell rang." } }),
    ),
    http.post(url(runs + "/screenplay-preview"), async ({ request }) => {
      const body = (await request.json()) as Schema["ScreenplaySelection"];
      expect(body.scene_ids).toEqual(["a", "c", "d", "e"]);
      return HttpResponse.json({
        context_digest: "0".repeat(64),
        scenes: ["a", "d"].map((id) => ({
          scene_id: id,
          source_version_id: `prose-${id}`,
          input_characters: 200,
          output_cap_tokens: 100,
          estimate: null,
          known_cost_usd: "0.21",
          unknown_cost_calls: 0,
          unsettled_calls: 0,
          active_runs: 0,
          budget_usd: "0.2",
          budget_reached: id === "a",
        })),
        skipped_scene_ids: ["c"],
        no_room: [
          {
            scene_id: "e",
            source_version_id: "prose-e",
            length: 3000,
            limit: 2000,
            needed_output_tokens: 500,
          },
        ],
        calls: 2,
        output_cap_tokens: 100,
        estimate: null,
        pricing_status: "priced",
        budget_unreliable: false,
        budget_every_run: false,
      } satisfies Schema["ScreenplayPreview"]);
    }),
    http.post(url(runs), async ({ request }) => {
      const received = (await request.json()) as Schema["RunCreate"];
      submissions.push(received);
      if (submissions.length === 3)
        return error(
          409,
          "scenes.budget_confirmation_stale",
          "A run may have started.",
        );
      if (submissions.length === 4)
        return HttpResponse.json(
          {
            error: {
              code: "scenes.submission_changed",
              message: "Look for a previous run.",
              params: { context_changed: true },
            },
          },
          { status: 409 },
        );
      return submissions.length < 3
        ? HttpResponse.json(
            {
              error: {
                code: "scenes.adaptation_no_room",
                message: "Review the scenes at budget",
                params: {
                  confirmation: submissions.length + "." + "a".repeat(64),
                  no_room: [
                    {
                      scene_id: "e",
                      source_version_id: "prose-e",
                      length: 3000,
                      limit: 2000,
                      needed_output_tokens: 500,
                    },
                  ],
                  scenes: [
                    {
                      scene_id: "a",
                      known_cost_usd: "0.21",
                      unknown_cost_calls: 0,
                      budget_usd: submissions.length === 1 ? "0.2" : "0.3",
                      new_budget_usd:
                        submissions.length === 1 ? "0.41" : "0.51",
                    },
                  ],
                },
              },
            },
            { status: 409 },
          )
        : error(429, "assist.too_many_runs", "No run was started.");
    }),
  );
  await renderWithProviders({ path: route });
  const button = await screen.findByRole("button", {
    name: "Adapt the next ten",
  });
  await waitFor(() => expect(button).toBeEnabled());
  await userEvent.click(button);
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByText("2 planned model calls")).toBeVisible();
  expect(dialog.getByText("No chosen prose for this scene.")).toBeVisible();
  expect(dialog.getByText("Left out")).toBeVisible();
  expect(submissions).toHaveLength(0);
  await userEvent.selectOptions(
    dialog.getByRole("combobox", { name: "Model tier" }),
    "fast",
  );
  await waitFor(() =>
    expect(
      dialog.getByRole("button", { name: "Start adaptation" }),
    ).toBeEnabled(),
  );
  await userEvent.click(
    dialog.getByRole("button", { name: "Start adaptation" }),
  );
  expect(await dialog.findByText("Review the scenes at budget")).toBeVisible();
  expect(submissions).toHaveLength(1);
  expect(
    dialog.getByText("Continuing raises the limit to USD 0.41."),
  ).toBeVisible();
  const skip = dialog.getByRole("button", {
    name: "Skip scenes at budget and 1 that do not fit. Adapt the other 1",
  });
  await userEvent.click(skip);
  expect(
    await dialog.findByText("Continuing raises the limit to USD 0.51."),
  ).toBeVisible();
  expect(
    dialog.queryByText("Continuing raises the limit to USD 0.41."),
  ).not.toBeInTheDocument();
  await userEvent.click(skip);
  expect(
    await dialog.findByText(
      "The budget changed and this request did not start a run. Review the plan before starting.",
    ),
  ).toBeVisible();
  expect(dialog.queryByText("A run may have started.")).not.toBeInTheDocument();
  expect(submissions[2]).toMatchObject({
    budget_confirmation: "2." + "a".repeat(64),
    session_id: submissions[0]?.session_id,
    options: { screenplay_tier: "fast" },
    skip_over_budget: true,
    skip_no_room: true,
    anchor: { scene_ids: ["a", "c", "d", "e"] },
  });
  expect(submissions).toHaveLength(3);
  const start = dialog.getByRole("button", { name: "Start adaptation" });
  await waitFor(() => expect(start).toBeEnabled());
  await userEvent.click(start);
  expect(
    await dialog.findByText(
      "The chosen prose or other material to send changed. This request did not start a run. Review the new plan.",
    ),
  ).toBeVisible();
  expect(
    dialog.queryByText("Look for a previous run."),
  ).not.toBeInTheDocument();
  expect(submissions).toHaveLength(4);
  expect(submissions[3]?.budget_confirmation).toBeUndefined();
});
