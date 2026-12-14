// @vitest-environment jsdom

import "@testing-library/jest-dom/vitest";
import {
  act,
  configure,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import { createApi } from "../src/api/client";
import type { components } from "../src/api/schema";
import { cardResource, incompleteRows } from "../src/features/cards/card-data";
import "../src/features/cards/cards.route";
import { getDraftStore } from "../src/shared/draft-store";
import {
  account,
  accessible,
  error,
  mockProject,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

type Card = components["schemas"]["EntityOutput"];
const route = `/p/${project.id}/cards`;
const collection = `/api/projects/${project.id}/entities`;
const time = "2025-01-01T00:00:00Z";
const pilot: Card = {
  id: "00000000-0000-4000-8000-000000000201",
  project_id: project.id,
  name: "Harbour pilot",
  kind: "character",
  summary: "Meets every arriving ship.",
  aliases: [],
  revision: 4,
  data: {
    persona: { role: "Pilot" },
    true_self: { identity: "Works for the harbour watch" },
  },
  provenance: null,
  sources: [],
  secret: false,
  created_at: time,
  updated_at: time,
};
const lookout: Card = {
  ...pilot,
  id: "00000000-0000-4000-8000-000000000202",
  name: "Hill lookout",
};

useTestServer();
configure({ asyncUtilTimeout: 10_000 });
vi.setConfig({ testTimeout: 25_000 });

it("keeps both extra values in the draft when their field names collide", () => {
  expect(
    incompleteRows({
      "data.extra_fields": [
        { key: "Keepsake", value: "Copper bell" },
        { key: "Keepsake", value: "Glass bead" },
      ],
    }),
  ).toBe(true);
});

function lists(cards: Card[] = [pilot, lookout]) {
  return http.get(url(collection), ({ request }) => {
    const filter = new URL(request.url).searchParams;
    const q = filter.get("q")?.toLowerCase() ?? "";
    const offset = Number(filter.get("offset") ?? 0);
    const limit = Number(filter.get("limit") ?? 50);
    return HttpResponse.json<Card[]>(
      cards
        .filter(
          (card) =>
            card.kind === filter.get("kind") &&
            card.name.toLowerCase().includes(q),
        )
        .slice(offset, offset + limit),
    );
  });
}

function details() {
  return http.get(url(collection + "/:id"), ({ params }) =>
    HttpResponse.json(params.id === lookout.id ? lookout : pilot),
  );
}

it("loads, groups, pages and searches cards with accessible controls", async () => {
  mockProject();
  server.use(
    lists([
      ...Array.from({ length: 26 }, (_, index) => ({
        ...pilot,
        id: `${pilot.id}-${index}`,
        name: `Pilot ${index + 1}`,
      })),
      lookout,
    ]),
    details(),
  );
  await renderWithProviders({ path: route });
  expect(
    await screen.findByRole("heading", { name: "Choose a card" }),
  ).toBeVisible();
  expect(await screen.findByRole("button", { name: "Pilot 1" })).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Pilot 26" }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(await screen.findByRole("button", { name: "Pilot 26" })).toBeVisible();
  fireEvent.change(screen.getByRole("searchbox", { name: "Search cards" }), {
    target: { value: "lookout" },
  });
  await waitFor(() => {
    expect(
      screen.queryByRole("button", { name: "Pilot 26" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: lookout.name })).toBeVisible();
  });
});

it("shows the public and hidden side together and saves only the changed fields", async () => {
  mockProject();
  let current = pilot;
  let payload: unknown;
  const write = vi.fn(async ({ request }: { request: Request }) => {
    payload = await request.json();
    current = {
      ...pilot,
      revision: 5,
      summary: "Keeps a light in the pilot house.",
    };
    return HttpResponse.json(current);
  });
  server.use(
    lists(),
    http.get(url(collection + "/:id"), ({ params }) =>
      HttpResponse.json(params.id === lookout.id ? lookout : pilot),
    ),
    http.patch(url(collection + "/:id"), write),
  );
  await renderWithProviders({ path: `${route}/${pilot.id}` });
  expect(
    await screen.findByRole("heading", { name: "Public side" }),
  ).toBeVisible();
  expect(screen.getByRole("heading", { name: "Hidden side" })).toBeVisible();
  expect(screen.getByText("Relations")).toBeVisible();
  expect(screen.queryByText("Provenance and sources")).not.toBeInTheDocument();
  expect(screen.getByLabelText("True identity")).toHaveValue(
    "Works for the harbour watch",
  );
  await accessible();
  const field = screen.getByLabelText("Summary");
  fireEvent.change(field, {
    target: { value: "Keeps a light in the pilot house." },
  });
  await act(async () => {
    fireEvent.blur(field);
  });
  fireEvent.change(screen.getByLabelText("Note for this revision (optional)"), {
    target: { value: "Updated after checking the route." },
  });
  fireEvent.keyDown(field, {
    key: "s",
    ctrlKey: true,
    isComposing: true,
    keyCode: 229,
  });
  expect(write).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Revision 5")).toBeVisible();
  expect(payload).toEqual({
    revision: 4,
    summary: "Keeps a light in the pilot house.",
    note: "Updated after checking the route.",
  });
  fireEvent.click(screen.getByRole("button", { name: lookout.name }));
  expect(
    await screen.findByRole("heading", { name: lookout.name }),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: pilot.name }));
  expect(await screen.findByLabelText("Summary")).toHaveValue(current.summary);
});

it("keeps failed text when switching cards", async () => {
  mockProject();
  server.use(
    lists(),
    details(),
    http.patch(url(collection + "/:id"), () =>
      error(422, "validation_failed", "The draft cannot be saved yet."),
    ),
  );
  await renderWithProviders({ path: `${route}/${pilot.id}` });
  const summary = await screen.findByLabelText("Summary");
  fireEvent.change(summary, { target: { value: "Sample unsaved work." } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(
    await screen.findByText(/The draft cannot be saved yet\./u),
  ).toBeVisible();
  expect(screen.queryByText(/Automatic saving/u)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: lookout.name }));
  expect(
    await screen.findByRole("heading", { name: lookout.name }),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: pilot.name }));
  expect(await screen.findByLabelText("Summary")).toHaveValue(
    "Sample unsaved work.",
  );
});

it.each([401, 404, 422])(
  "can save a new card again after HTTP %s",
  async (status) => {
    mockProject();
    const created = { ...pilot, name: "New pilot", revision: 1 };
    const post = vi
      .fn()
      .mockReturnValueOnce(
        error(
          status,
          status === 401
            ? "auth.authentication_required"
            : status === 404
              ? "not_found"
              : "refused",
          "Could not create the card.",
        ),
      )
      .mockImplementation(() => HttpResponse.json(created, { status: 201 }));
    server.use(
      lists(),
      http.get(url(collection + "/:id"), () => HttpResponse.json(created)),
      http.post(url(collection), post),
    );
    const first = await renderWithProviders({ path: `${route}/new` });
    fireEvent.change(await screen.findByLabelText("Name"), {
      target: { value: created.name },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    if (status === 401) {
      expect(
        await screen.findByRole("heading", {
          name: "Open Inkstage from its shortcut",
        }),
      ).toBeVisible();
    } else {
      expect(
        await screen.findByText("Could not create the card."),
      ).toBeVisible();
      expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    }
    first.unmount();

    await renderWithProviders({ path: `${route}/new` });
    expect(await screen.findByLabelText("Name")).toHaveValue(created.name);
    expect(screen.queryByRole("button", { name: "Create anyway" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    expect(
      await screen.findByRole("heading", { name: created.name }),
    ).toBeVisible();
  },
);

it("keeps an uncertain card creation protected after reopening and retries only explicitly", async () => {
  mockProject();
  const created = {
    ...pilot,
    name: "New pilot",
    summary: "Invented sample",
    revision: 1,
  };
  const post = vi
    .fn()
    .mockImplementationOnce(() => HttpResponse.error())
    .mockImplementation(() => HttpResponse.json(created, { status: 201 }));
  server.use(
    lists(),
    http.get(url(collection + "/:id"), () => HttpResponse.json(created)),
    http.post(url(collection), post),
  );
  const first = await renderWithProviders({ path: `${route}/new` });
  fireEvent.change(await screen.findByLabelText("Name"), {
    target: { value: created.name },
  });
  fireEvent.change(screen.getByLabelText("Summary"), {
    target: { value: created.summary },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText(/This card may already exist/u)).toBeVisible();
  first.unmount();

  await renderWithProviders({ path: `${route}/new` });
  expect(await screen.findByLabelText("Summary")).toHaveValue(created.summary);
  expect(
    screen.getByRole("link", { name: "Check the card list" }),
  ).toHaveAttribute("href", route);
  expect(screen.getByRole("button", { name: "Copy all text" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  fireEvent.keyDown(screen.getByLabelText("Summary"), {
    key: "s",
    ctrlKey: true,
  });
  expect(post).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "Create anyway" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(
    await screen.findByRole("heading", { name: created.name }),
  ).toBeVisible();
});

it("rebases newer typing after an explicitly requested save", async () => {
  mockProject();
  const id = "00000000-0000-4000-8000-000000000204";
  let current = { ...pilot, id };
  let release = () => {};
  const response = new Promise<void>((resolve) => {
    release = resolve;
  });
  const write = vi.fn(async ({ request }: { request: Request }) => {
    const body = await request.json();
    await response;
    current = {
      ...current,
      summary: body.summary,
      revision: body.revision + 1,
    };
    return HttpResponse.json(current);
  });
  server.use(
    lists([current]),
    http.get(url(collection + "/:id"), () => HttpResponse.json(current)),
    http.patch(url(collection + "/:id"), write),
  );
  const { language } = await renderWithProviders({
    path: `${route}/${id}`,
  });
  const summary = await screen.findByLabelText("Summary");
  fireEvent.change(summary, { target: { value: "First edit." } });
  const store = await getDraftStore();
  const api = createApi(language, () => {});
  await act(async () => {
    await store.flush(account.id, api);
  });
  expect(write).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(write).toHaveBeenCalledTimes(1));
  fireEvent.change(summary, { target: { value: "Keeps this newer text." } });
  await act(async () => release());
  expect(await screen.findByText("Revision 5")).toBeVisible();
  expect(summary).toHaveValue("Keeps this newer text.");
  expect(store.list(account.id)[0]).toMatchObject({
    revision: 5,
    fields: { summary: "Keeps this newer text." },
  });

  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Revision 6")).toBeVisible();
  expect(store.list(account.id)).toEqual([]);
});

it("compares the latest card with the draft after a revision conflict", async () => {
  mockProject();
  let current = pilot;
  server.use(
    lists(),
    http.get(url(collection + "/:id"), ({ params }) =>
      HttpResponse.json(params.id === lookout.id ? lookout : current),
    ),
  );
  const write = vi.fn(async ({ request }: { request: Request }) => {
    const body = await request.json();
    if (body.revision === 4) {
      current = { ...pilot, revision: 5, summary: "Another author's save." };
      return error(409, "revision_conflict", "The card has changed.", {
        current_revision: 5,
      });
    }
    current = { ...current, revision: 6, summary: body.summary };
    return HttpResponse.json(current);
  });
  server.use(http.patch(url(collection + "/:id"), write));
  const store = await getDraftStore();
  store.write(
    {
      accountId: account.id,
      projectId: project.id,
      resource: cardResource,
      resourceId: pilot.id,
    },
    pilot.revision,
    pilot.name,
    { "data.relations": [{ entity_id: lookout.id, label: "Old shipmate" }] },
  );
  await renderWithProviders({ path: `${route}/${pilot.id}` });
  fireEvent.change(await screen.findByLabelText("Summary"), {
    target: { value: "My card draft." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  const dialog = await screen.findByRole("dialog", {
    name: /Harbour pilot.*has changed/u,
  });
  expect(within(dialog).getByText("My card draft.")).toBeVisible();
  expect(within(dialog).getByText("Another author's save.")).toBeVisible();
  expect(
    await within(dialog).findByText("Hill lookout · Old shipmate"),
  ).toBeVisible();
  expect(within(dialog).queryByText(new RegExp(lookout.id, "u"))).toBeNull();
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Keep my draft" }),
  );
  expect(await screen.findByText("Revision 6")).toBeVisible();
  expect(write).toHaveBeenCalledTimes(2);
});

it("focuses Restore after deletion and explains how to reopen the draft on a missing card", async () => {
  mockProject();
  let deleted = false;
  server.use(
    lists(),
    http.get(url(collection + "/:id"), () =>
      deleted
        ? error(404, "not_found", "Card not found.")
        : HttpResponse.json(pilot),
    ),
    http.delete(url(collection + "/:id"), () => {
      deleted = true;
      return new HttpResponse(null, { status: 204 });
    }),
  );
  const first = await renderWithProviders({ path: `${route}/${pilot.id}` });
  fireEvent.change(await screen.findByLabelText("Summary"), {
    target: { value: "Retain this draft." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
  const restore = await screen.findByRole("button", { name: "Restore" });
  await waitFor(() => expect(restore).toHaveFocus());
  first.unmount();

  await renderWithProviders({ path: `${route}/${pilot.id}` });
  expect(
    await screen.findByText(
      /Restore the card from Recently deleted to reopen it/u,
    ),
  ).toBeVisible();
});

it("shows a retryable load error inside the cards workspace", async () => {
  mockProject();
  server.use(
    lists(),
    http.get(url(collection + "/:id"), () =>
      error(503, "unexpected", "Could not load this card."),
    ),
  );
  await renderWithProviders({ path: `${route}/${pilot.id}` });
  expect(await screen.findByText("Could not load this card.")).toBeVisible();
  server.use(details());
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(
    await screen.findByRole("heading", { name: pilot.name }),
  ).toBeVisible();
});

it("keeps a new card as a local draft when leaving or flushing on sign-out", async () => {
  mockProject();
  const create = vi.fn(() => HttpResponse.json(pilot));
  server.use(lists(), details(), http.post(url(collection), create));
  const { language } = await renderWithProviders({ path: `${route}/new` });
  fireEvent.change(await screen.findByLabelText("Name"), {
    target: { value: "A draft only" },
  });
  fireEvent.click(screen.getByRole("button", { name: lookout.name }));
  expect(
    await screen.findByRole("heading", { name: lookout.name }),
  ).toBeVisible();

  const store = await getDraftStore();
  await act(async () => {
    await store.flush(
      account.id,
      createApi(language, () => {}),
    );
  });
  expect(create).not.toHaveBeenCalled();
  expect(store.list(account.id)).toEqual([
    expect.objectContaining({
      fields: { name: "A draft only" },
      scope: expect.objectContaining({ resourceId: "new" }),
    }),
  ]);
  fireEvent.click(screen.getByRole("button", { name: "New card draft" }));
  expect(await screen.findByLabelText("Name")).toHaveValue("A draft only");
});

it("leaves an unconfirmed creation in drafts without sending a second request", async () => {
  mockProject();
  const create = vi.fn(() => HttpResponse.error());
  server.use(lists(), details(), http.post(url(collection), create));
  await renderWithProviders({ path: `${route}/new` });
  const name = await screen.findByLabelText("Name");
  fireEvent.change(name, { target: { value: "Unconfirmed card" } });
  const save = screen.getByRole("button", { name: "Save" });
  fireEvent.click(save);

  expect(await screen.findByText(/This card may already exist/u)).toBeVisible();
  expect(name).toHaveValue("Unconfirmed card");
  expect(save).toBeDisabled();
  expect(create).toHaveBeenCalledTimes(1);
});
