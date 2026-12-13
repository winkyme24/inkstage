// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/scenes/scenes.route";
import { sceneResource, scopeFor } from "../src/features/scenes/scene-data";
import { getDraftStore } from "../src/shared/draft-store";
import {
  accessible,
  account,
  error,
  mockProject,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

type Scene = components["schemas"]["SceneDetail"];
type Patch = components["schemas"]["ScenePatch"];
const route = `/p/${project.id}/scenes`;
const endpoint = url(`/api/projects/${project.id}/scenes`);
const outline = url(`/api/projects/${project.id}/outline/nodes`);
const sample: Scene = {
  id: "first-scene",
  title: "Copper gate",
  narrative_pos: 1,
  revision: 1,
  status: "idea",
  chosen_version_id: null,
  chosen_unfinished: false,
  draft_differs: false,
  deleted_at: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  budget_usd: null,
  brief: { schema_version: 1, notes: "", reveals: "" },
  cast: [],
  place_id: null,
  missing_cards: { cast: [], extra_card_ids: [], place_id: null, pov_id: null },
};
const second: Scene = {
  ...sample,
  id: "second-scene",
  title: "Red lantern",
  narrative_pos: 2,
};

function fixture(scenes: Scene[] = [sample]) {
  mockProject();
  server.use(
    http.get(endpoint, () => HttpResponse.json(scenes)),
    http.get(`${endpoint}/:id`, ({ params }) =>
      HttpResponse.json(scenes.find(({ id }) => id === params.id) ?? sample),
    ),
    http.get(outline, () => HttpResponse.json({ tree: [], unplaced: [] })),
  );
}
useTestServer();

it("shows loading before the empty scene welcome", async () => {
  fixture([]);
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.get(endpoint, async () => {
      await wait;
      return HttpResponse.json([]);
    }),
  );
  const { container } = await renderWithProviders({ path: route });
  try {
    const sidebar = await screen.findByRole("region", {
      name: "Reading order",
    });
    expect(within(sidebar).getByRole("status")).toHaveTextContent("Loading…");
  } finally {
    release();
  }
  expect(
    await screen.findByRole("heading", { name: "Start with a scene" }),
  ).toBeVisible();
  await accessible(container);
});

it("retries a failed scene list load", async () => {
  fixture();
  let fail = true;
  server.use(
    http.get(endpoint, () =>
      fail
        ? error(500, "server_error", "Could not load scenes")
        : HttpResponse.json([sample]),
    ),
  );
  await renderWithProviders({ path: route });
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Could not load scenes",
  );
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(
    await screen.findByRole("heading", { name: sample.title }),
  ).toBeVisible();
});

it("creates a scene by keyboard and shows its plan", async () => {
  const scenes: Scene[] = [];
  fixture(scenes);
  server.use(
    http.post(endpoint, async ({ request }) => {
      const body =
        (await request.json()) as components["schemas"]["SceneCreate"];
      const result = { ...sample, title: body.title, narrative_pos: null };
      scenes.push(result);
      return HttpResponse.json(result, { status: 201 });
    }),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: route });
  await user.click(await screen.findByRole("button", { name: "New scene" }));
  const dialog = screen.getByRole("dialog");
  const title = within(dialog).getByRole("textbox", { name: "Scene title" });
  expect(title).toHaveFocus();
  await user.type(title, "Rain on the bridge");
  fireEvent.compositionStart(title);
  fireEvent.submit(title.closest("form")!);
  expect(scenes).toHaveLength(0);
  fireEvent.compositionEnd(title);
  await user.keyboard("{Enter}");
  expect(
    await screen.findByRole("heading", { name: "Rain on the bridge" }),
  ).toBeVisible();
});

it("keeps the earlier scene position and preserves the current selection on reorder", async () => {
  const unfinished = {
    ...second,
    draft_differs: true,
    chosen_unfinished: true,
  };
  const scenes = [sample, unfinished];
  fixture(scenes);
  const move = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({
      placed: true,
      before_id: sample.id,
      revision: 1,
    });
    const updated = { ...unfinished, narrative_pos: 0, revision: 2 };
    scenes.splice(0, 2, updated, sample);
    return HttpResponse.json(updated);
  });
  server.use(http.post(`${endpoint}/${second.id}/move`, move));
  const user = userEvent.setup();
  await renderWithProviders({ path: `${route}/${second.id}` });
  await screen.findByRole("heading", { name: second.title });
  await user.click(screen.getByRole("button", { name: "Reorder" }));
  await user.click(
    screen.getByRole("button", { name: "Move “Red lantern” up" }),
  );
  await waitFor(() => expect(move).toHaveBeenCalledOnce());
  const table = screen.getByRole("table");
  await waitFor(() =>
    expect(within(table).getAllByRole("row")[1]).toHaveTextContent(
      second.title,
    ),
  );
  const firstRow = within(table).getAllByRole("row")[1]!;
  expect(firstRow).toHaveTextContent("Draft differs");
  expect(firstRow).toHaveTextContent("Not finished");
  await user.click(screen.getByRole("button", { name: "Done" }));
  expect(
    await screen.findByRole("heading", { name: second.title }),
  ).toBeVisible();
});

it("keeps new input during a slow save and asks before discarding it", async () => {
  fixture();
  const update = vi.fn();
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.patch(`${endpoint}/${sample.id}`, async ({ request }) => {
      const patch = (await request.json()) as Patch;
      update(patch);
      await wait;
      return HttpResponse.json({
        ...sample,
        revision: 2,
        brief: { ...sample.brief, ...patch.brief },
      });
    }),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: `${route}/${sample.id}` });
  const notes = await screen.findByRole("textbox", {
    name: "Notes for this scene",
  });
  fireEvent.change(notes, { target: { value: "The gate opens." } });
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(update).toHaveBeenCalledOnce());
  fireEvent.change(notes, { target: { value: "The gate opens at noon." } });
  release();
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled(),
  );
  expect(notes).toHaveValue("The gate opens at noon.");
  await user.click(screen.getByRole("button", { name: "Discard changes" }));
  const dialog = screen.getByRole("dialog", { name: "Discard your changes?" });
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(notes).toHaveValue("The gate opens at noon.");
});

it("retains the plan and explains a failed save beside the editor", async () => {
  fixture();
  server.use(
    http.patch(`${endpoint}/${sample.id}`, () =>
      error(422, "validation_failed", "This plan could not be saved"),
    ),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: `${route}/${sample.id}` });
  const notes = await screen.findByRole("textbox", {
    name: "Notes for this scene",
  });
  fireEvent.change(notes, { target: { value: "Keep these notes." } });
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "This plan could not be saved",
  );
  expect(notes).toHaveValue("Keep these notes.");
});

it("reviews the latest revision without losing a locally edited field", async () => {
  let serverScene = sample;
  fixture();
  server.use(
    http.get(`${endpoint}/${sample.id}`, () => HttpResponse.json(serverScene)),
    http.patch(`${endpoint}/${sample.id}`, async ({ request }) => {
      const patch = (await request.json()) as Patch;
      if (patch.revision !== serverScene.revision)
        return error(409, "revision_conflict", "The scene changed elsewhere.");
      expect(patch.brief?.reveals).toBe("The clock stopped.");
      serverScene = {
        ...serverScene,
        revision: 3,
        brief: { ...serverScene.brief, ...patch.brief },
      };
      return HttpResponse.json(serverScene);
    }),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: `${route}/${sample.id}` });
  const notes = await screen.findByRole("textbox", {
    name: "Notes for this scene",
  });
  fireEvent.change(notes, { target: { value: "My local notes." } });
  serverScene = {
    ...sample,
    revision: 2,
    brief: { ...sample.brief, reveals: "The clock stopped." },
  };
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("The scene changed elsewhere.")).toBeVisible();
  await user.click(
    screen.getByRole("button", { name: "See the latest saved version" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "Latest saved plan",
  });
  expect(within(dialog).getByText("The clock stopped.")).toBeVisible();
  await user.click(
    within(dialog).getByRole("button", { name: "Keep my edits" }),
  );
  expect(notes).toHaveValue("My local notes.");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(serverScene.brief.notes).toBe("My local notes."));
});

it("writes named style samples using the settings revision", async () => {
  mockProject();
  const endpoint = url(`/api/projects/${project.id}/writing`);
  const settings: components["schemas"]["Writing"] = {
    revision: 4,
    scene_length: 2500,
    scene_budget_usd: "2",
    context_size: "standard",
    style_samples: [],
    style_notes: "",
    revealed_before: "",
  };
  const save = vi.fn(async ({ request }: { request: Request }) => {
    const input = (await request.json()) as typeof settings;
    expect(input.revision).toBe(4);
    expect(input.style_samples).toEqual([
      { label: "Silence", text: "The bell did not ring." },
    ]);
    return HttpResponse.json({ ...input, revision: 5 });
  });
  server.use(
    http.get(endpoint, () => HttpResponse.json(settings)),
    http.put(endpoint, save),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: `/p/${project.id}/settings/writing` });
  await user.click(
    await screen.findByRole("button", { name: "+ Add style sample" }),
  );
  fireEvent.change(screen.getByRole("textbox", { name: "Sample name" }), {
    target: { value: "Silence" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Sample text" }), {
    target: { value: "The bell did not ring." },
  });
  await user.click(screen.getByRole("button", { name: "Save settings" }));
  await waitFor(() => expect(save).toHaveBeenCalledOnce());
});

it("preserves plan text when saving ends the session", async () => {
  const scene = { ...sample, id: "session-ended-scene" };
  fixture([scene]);
  const write = vi.fn(() =>
    error(401, "auth.authentication_required", "Sign in again."),
  );
  server.use(http.patch(`${endpoint}/${scene.id}`, write));
  const user = userEvent.setup();
  await renderWithProviders({ path: `${route}/${scene.id}` });
  const notes = await screen.findByRole("textbox", {
    name: "Notes for this scene",
  });
  fireEvent.change(notes, { target: { value: "The window was left ajar." } });
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(write).toHaveBeenCalledOnce());
  await screen.findByRole("button", { name: "Sign in" });
  const store = await getDraftStore();
  const draft = store.list(
    account.id,
    scopeFor(account.id, project.id, sceneResource, scene.id),
  )[0]!;
  expect(draft.fields.notes).toBe("The window was left ajar.");
  expect(store.isStored(draft)).toBe(true);
});
