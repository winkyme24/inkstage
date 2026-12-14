// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/scenes/scenes.route";
import { sceneKeys } from "../src/features/scenes/keys";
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
    http.get(url(`/api/projects/${project.id}/assist/runs`), () =>
      HttpResponse.json([]),
    ),
  );
}
useTestServer();

it("keeps writing settings mounted and editable through a failed refresh", async () => {
  mockProject();
  const mount = vi.spyOn(QueryClient.prototype, "mount");
  const writing = {
    context_size: "standard",
    revealed_before: "",
    revision: 1,
    scene_budget_usd: "2",
    scene_length: 2500,
    style_notes: "",
  } satisfies components["schemas"]["Writing"];
  let offline = false;
  server.use(
    http.get(url(`/api/projects/${project.id}/writing`), () =>
      offline
        ? error(503, "unexpected", "Temporarily offline")
        : HttpResponse.json(writing),
    ),
  );
  await renderWithProviders({ path: `/p/${project.id}/settings/writing` });
  const cache = mount.mock.contexts[0] as QueryClient;
  mount.mockRestore();
  const notes = await screen.findByRole("textbox", { name: "Style notes" });
  fireEvent.change(notes, { target: { value: "Use short lines." } });
  offline = true;
  await act(async () => {
    await cache.invalidateQueries({
      queryKey: sceneKeys.writing(project.id),
      exact: true,
    });
  });
  expect(cache.getQueryState(sceneKeys.writing(project.id))?.status).toBe(
    "error",
  );
  expect(screen.getByRole("textbox", { name: "Style notes" })).toBe(notes);
  fireEvent.change(notes, {
    target: { value: "Use short lines and simple verbs." },
  });
  expect(notes).toHaveValue("Use short lines and simple verbs.");
  expect(screen.getByRole("button", { name: "Save settings" })).toBeEnabled();
});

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

it.each(["rename", "move"] as const)(
  "keeps unsaved notes ready to save after an own %s",
  async (operation) => {
    const original = { ...second, id: "revision-" + operation };
    let current = original;
    const scenes = [sample, current];
    fixture(scenes);
    const save = vi.fn(async ({ request }: { request: Request }) => {
      const patch = (await request.json()) as Patch;
      expect(patch.revision).toBe(current.revision);
      current = {
        ...current,
        title: patch.title ?? current.title,
        brief: patch.brief ?? current.brief,
        revision: current.revision + 1,
      };
      scenes[scenes.findIndex(({ id }) => id === current.id)] = current;
      return HttpResponse.json(current);
    });
    const move = vi.fn(() => {
      current = { ...current, narrative_pos: 0, revision: 2 };
      scenes.splice(0, 2, current, sample);
      return HttpResponse.json(current);
    });
    server.use(
      http.patch(`${endpoint}/${original.id}`, save),
      http.post(`${endpoint}/${original.id}/move`, move),
    );
    const user = userEvent.setup();
    await renderWithProviders({ path: `${route}/${original.id}` });
    const note = await screen.findByRole("textbox", {
      name: "Notes for this scene",
    });
    fireEvent.change(note, {
      target: { value: "These notes are still mine." },
    });
    if (operation === "rename") {
      await user.click(screen.getByRole("button", { name: "Rename scene" }));
      const dialog = screen.getByRole("dialog");
      fireEvent.change(
        within(dialog).getByRole("textbox", { name: "Scene title" }),
        { target: { value: "Renamed scene" } },
      );
      await user.click(within(dialog).getByRole("button", { name: "Save" }));
      await screen.findByRole("heading", { name: "Renamed scene" });
    } else {
      await user.click(screen.getByRole("button", { name: "Reorder" }));
      await user.click(
        screen.getByRole("button", { name: "Move “Red lantern” up" }),
      );
      await waitFor(() => expect(move).toHaveBeenCalledOnce());
      await within(screen.getByRole("table")).findByRole("button", {
        name: "Move “Red lantern” down",
      });
      await user.click(screen.getByRole("button", { name: "Done" }));
    }
    expect(
      await screen.findByRole("textbox", { name: "Notes for this scene" }),
    ).toHaveValue("These notes are still mine.");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Save" })).toBeEnabled(),
    );
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(current.brief.notes).toBe("These notes are still mine."),
    );
    expect(current.revision).toBe(3);
  },
);

it("opens details and focuses each invalid field before saving", async () => {
  const scene = {
    ...sample,
    id: "invalid-details",
    brief: { ...sample.brief, reveals: "First line." },
  };
  fixture([scene]);
  const save = vi.fn(() => HttpResponse.json(scene));
  server.use(http.patch(`${endpoint}/${scene.id}`, save));
  const user = userEvent.setup();
  await renderWithProviders({ path: `${route}/${scene.id}` });
  await screen.findByRole("heading", { name: scene.title });
  const more = screen.getByText("More about this scene", { exact: true });
  await user.click(more);
  const target = screen.getByRole("spinbutton", { name: "Target length" });
  fireEvent.change(target, { target: { value: "10000" } });
  await user.click(more);
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(more.closest("details")).toHaveAttribute("open");
  expect(target).toHaveFocus();
  expect(
    screen.getByText("Enter a whole number between 1 and 8,000."),
  ).toBeVisible();
  expect(save).not.toHaveBeenCalled();
  fireEvent.change(target, { target: { value: "2300" } });
  const reveal = screen.getByRole("textbox", {
    name: "What this scene reveals",
  });
  fireEvent.change(reveal, { target: { value: "One line.\nAnother line." } });
  await user.click(more);
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(more.closest("details")).toHaveAttribute("open");
  expect(reveal).toHaveFocus();
  expect(screen.getByText("Write the reveal on one line.")).toBeVisible();
  expect(reveal).toHaveValue("One line.\nAnother line.");
  expect(save).not.toHaveBeenCalled();
});

it("asks before signing out and keeps the plan unsaved", async () => {
  const scene = { ...sample, id: "sign-out-plan" };
  fixture([scene]);
  const save = vi.fn(() => HttpResponse.json(scene));
  const logout = vi.fn(() => new HttpResponse(null, { status: 204 }));
  server.use(
    http.patch(`${endpoint}/${scene.id}`, save),
    http.delete(url("/api/local/session"), logout),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: `${route}/${scene.id}` });
  const notes = await screen.findByRole("textbox", {
    name: "Notes for this scene",
  });
  fireEvent.change(notes, {
    target: { value: "Leave this for another evening." },
  });
  await user.click(screen.getByRole("button", { name: "Lock Inkstage" }));
  const dialog = await screen.findByRole("dialog", {
    name: "Some drafts are still unsaved",
  });
  expect(within(dialog).getByText(scene.title)).toBeVisible();
  expect(save).not.toHaveBeenCalled();
  expect(logout).not.toHaveBeenCalled();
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
    brief: {
      ...sample.brief,
      notes: "Notes from the other window.",
      reveals: "The clock stopped.",
    },
  };
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("The scene changed elsewhere.")).toBeVisible();
  await user.click(
    screen.getByRole("button", { name: "See the latest saved version" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "Latest saved plan",
  });
  expect(within(dialog).getByText("My local notes.")).toBeVisible();
  expect(
    within(dialog).getByText("Notes from the other window."),
  ).toBeVisible();
  expect(
    within(dialog).queryByText("The clock stopped."),
  ).not.toBeInTheDocument();
  await user.click(
    within(dialog).getByRole("button", { name: "Keep my edits" }),
  );
  expect(notes).toHaveValue("My local notes.");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(serverScene.brief.notes).toBe("My local notes."));
});

it("shows both sets of named references before keeping a conflicting plan", async () => {
  const scene: Scene = {
    ...sample,
    id: "review-references",
    revision: 2,
    outline_node_ids: ["node-saved"],
    cast: [{ character_id: "cast-saved" }],
    place_id: "place-saved",
    brief: {
      ...sample.brief,
      pov_id: "pov-saved",
      extra_card_ids: ["extra-saved"],
      target_length: 2600,
    },
  };
  fixture([scene]);
  server.use(
    http.get(outline, () =>
      HttpResponse.json({
        tree: [
          { id: "node-mine", title: "My outline node", children: [] },
          { id: "node-saved", title: "Saved outline node", children: [] },
        ],
        unplaced: [],
      }),
    ),
    http.get(url(`/api/projects/${project.id}/entities/:id`), ({ params }) => {
      const [role, side] = String(params.id).split("-");
      return HttpResponse.json({
        id: params.id,
        name: `${side === "mine" ? "My" : "Saved"} ${role}`,
        kind: role === "place" ? "place" : "character",
        secret: false,
        data: {},
      });
    }),
  );
  const store = await getDraftStore();
  const scope = scopeFor(account.id, project.id, sceneResource, scene.id);
  store.write(scope, 1, scene.title, {
    outline_node_ids: ["node-mine"],
    cast: [{ character_id: "cast-mine" }],
    place_id: "place-mine",
    pov_id: "pov-mine",
    extra_card_ids: ["extra-mine"],
    target_length: 2300,
  });
  const user = userEvent.setup();
  await renderWithProviders({ path: `${route}/${scene.id}` });
  await user.click(
    await screen.findByRole("button", { name: "See the latest saved version" }),
  );
  const dialog = within(
    await screen.findByRole("dialog", { name: "Latest saved plan" }),
  );
  for (const value of [
    "My outline node",
    "Saved outline node",
    "My cast",
    "Saved cast",
    "My place",
    "Saved place",
    "My pov",
    "Saved pov",
    "My extra",
    "Saved extra",
    "2300",
    "2600",
  ])
    expect(await dialog.findByText(value, { exact: true })).toBeVisible();
  expect(
    dialog.getByRole("button", { name: "Use the saved values" }),
  ).toBeEnabled();
  await user.click(dialog.getByRole("button", { name: "Keep my edits" }));
  expect(store.list(account.id, scope)[0]?.revision).toBe(2);
  expect(store.list(account.id, scope)[0]?.fields.place_id).toBe("place-mine");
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
  await screen.findByRole("heading", {
    name: "Open Inkstage from its shortcut",
  });
  const store = await getDraftStore();
  const draft = store.list(
    account.id,
    scopeFor(account.id, project.id, sceneResource, scene.id),
  )[0]!;
  expect(draft.fields.notes).toBe("The window was left ajar.");
  expect(store.isStored(draft)).toBe(true);
});
