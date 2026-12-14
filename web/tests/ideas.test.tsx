// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient } from "@tanstack/react-query";
import {
  act,
  createEvent,
  fireEvent,
  screen,
  waitForElementToBeRemoved,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/ideas/ideas.route";
import {
  captureResource,
  editResource,
} from "../src/features/ideas/idea-drafts";
import { DraftStore, getDraftStore } from "../src/shared/draft-store";
import { ideasKey } from "../src/features/ideas/keys";
import { registerShellRoute } from "../src/shell/routes";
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

type Idea = components["schemas"]["IdeaOutput"];
type Deleted = components["schemas"]["DeletedIdeaOutput"];
const idea: Idea = {
  id: "00000000-0000-4000-8000-000000000005",
  project_id: project.id,
  text: "A kite catches on the observatory roof.",
  tags: ["roof"],
  status: "loose",
  created_at: project.created_at,
  updated_at: project.updated_at,
  verification: null,
};
const path = `/p/${project.id}/ideas`;
const ideasUrl = url(`/api/projects/${project.id}/ideas`);
const detailUrl = `${ideasUrl}/${idea.id}`;
const outlineUrl = url(`/api/projects/${project.id}/outline/nodes`);

registerShellRoute({
  path: "/p/:project/sample",
  Component: () => <h1>Another project page</h1>,
});
useTestServer();
afterEach(() => vi.restoreAllMocks());

function list(data: Idea[] = [idea]) {
  mockProject();
  server.use(
    http.get(ideasUrl, () => HttpResponse.json(data)),
    http.get(`${ideasUrl}/tags`, () =>
      HttpResponse.json<components["schemas"]["TagCount"][]>([
        { tag: "roof", count: 1 },
      ]),
    ),
  );
}

it("requires explicit permission to retry uncertain idea creation after reopening", async () => {
  list([]);
  const post = vi
    .fn()
    .mockImplementationOnce(() => HttpResponse.error())
    .mockImplementation(() => HttpResponse.json(idea, { status: 201 }));
  server.use(http.post(ideasUrl, post));
  const first = await renderWithProviders({ path });
  fireEvent.change(await screen.findByRole("textbox", { name: "New idea" }), {
    target: { value: idea.text },
  });
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(
    await screen.findByRole("button", { name: "Create anyway" }),
  ).toBeEnabled();
  first.unmount();

  await renderWithProviders({ path });
  const input = await screen.findByRole("textbox", { name: "New idea" });
  expect(input).toHaveValue(idea.text);
  fireEvent.keyDown(input, { key: "Enter" });
  expect(post).toHaveBeenCalledOnce();
  expect(
    screen.getByRole("link", { name: "Check the idea pool" }),
  ).toHaveAttribute("href", path);
  await userEvent.click(screen.getByRole("button", { name: "Create anyway" }));
  await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(2));
});

it("clears a capture that finishes saving after the author returns and keeps the source of the copy", async () => {
  list([]);
  const save = vi.fn();
  let finish: () => void = () => {};
  const pending = new Promise<void>((resolve) => {
    finish = resolve;
  });
  server.use(
    http.post(ideasUrl, async ({ request }) => {
      save(await request.json());
      await pending;
      return HttpResponse.json(idea, { status: 201 });
    }),
  );
  const other = new DraftStore("another-window", localStorage);
  const scope = {
    accountId: account.id,
    projectId: project.id,
    resource: captureResource,
    resourceId: "page",
  };
  const source = other.write(scope, 0, "Capture an idea", {
    text: idea.text,
  }).draft;
  const first = await renderWithProviders({ path });
  await userEvent.click(
    await screen.findByRole("button", { name: "Open draft" }),
  );
  const input = screen.getByRole("textbox", { name: "New idea" });
  expect(input).toHaveValue(idea.text);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(save).toHaveBeenCalledOnce());
  first.unmount();
  await renderWithProviders({ path });
  const returned = await screen.findByRole("textbox", { name: "New idea" });
  expect(returned).toHaveValue(idea.text);
  finish();
  await vi.waitFor(() => expect(returned).toHaveValue(""));
  expect(other.list(account.id, scope)).toEqual([source]);
});

it("opens recently deleted directly without loading tags", async () => {
  list([]);
  await renderWithProviders({ path: `${path}?view=trash` });
  expect(await screen.findByText("No recently deleted ideas")).toBeVisible();
  const sidebar = within(screen.getByRole("complementary"));
  expect(sidebar.queryByRole("region", { name: "Tags" })).toBeNull();
  expect(sidebar.queryByRole("status")).toBeNull();
});

it("keeps the screen frame while loading, offers retry, and shows the empty state", async () => {
  list([]);
  let finish: () => void = () => {};
  const pending = new Promise<void>((resolve) => {
    finish = resolve;
  });
  server.use(
    http.get(ideasUrl, async () => {
      await pending;
      return error(500, "sample_failure", "The ideas could not be loaded.");
    }),
  );
  await renderWithProviders({ path });
  expect(
    await screen.findByRole("heading", { name: "Idea pool" }),
  ).toBeVisible();
  expect(
    within(screen.getByRole("main")).getAllByText(/Loading/u).length,
  ).toBeGreaterThan(0);
  finish();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The ideas could not be loaded.",
  );
  list([]);
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("No kept ideas")).toBeVisible();
  await accessible();
});

it("requests text, status, and tag filters and shows the server's tag count", async () => {
  list();
  const query = vi.fn();
  server.use(
    http.get(ideasUrl, ({ request }) => {
      const args = new URL(request.url).searchParams;
      query(args.get("q"), args.get("status"), args.getAll("tag"));
      return HttpResponse.json([idea]);
    }),
  );
  await renderWithProviders({ path });
  expect(await screen.findByText(idea.text)).toBeVisible();
  expect(
    within(screen.getByRole("region", { name: "Tags" })).getByText("1"),
  ).toBeVisible();
  fireEvent.change(screen.getByRole("searchbox", { name: "Search ideas" }), {
    target: { value: "kite" },
  });
  await userEvent.click(screen.getByRole("button", { name: "Discarded" }));
  await userEvent.click(screen.getByRole("button", { name: "roof" }));
  await vi.waitFor(() =>
    expect(query).toHaveBeenLastCalledWith("kite", "discarded", ["roof"]),
  );
  await accessible();
});

it("keeps a failed quick capture in the header dialog and ignores Enter during composition", async () => {
  mockProject();
  const save = vi.fn();
  server.use(
    http.post(ideasUrl, async ({ request }) => {
      save(await request.json());
      return error(500, "sample_failure", "The idea could not be saved.");
    }),
  );
  await renderWithProviders({ path: `/p/${project.id}/sample` });
  expect(
    await screen.findByRole("heading", { name: "Another project page" }),
  ).toBeVisible();
  const trigger = within(screen.getByRole("banner")).getByRole("button", {
    name: "Capture an idea",
  });
  await userEvent.click(trigger);
  const dialog = await screen.findByRole("dialog");
  const input = within(dialog).getByRole("textbox", { name: "New idea" });
  expect(input).toHaveFocus();
  const draft = "纸风筝落在台阶上";
  fireEvent.compositionStart(input);
  fireEvent.change(input, { target: { value: draft } });
  fireEvent.keyDown(input, { key: "Enter", isComposing: true });
  fireEvent.submit(input.closest("form")!);
  expect(save).not.toHaveBeenCalled();
  fireEvent.compositionEnd(input);
  await userEvent.type(input, "{Enter}", { skipClick: true });
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    "The previous save may have gone through.",
  );
  expect(input).toHaveValue(draft);
  expect(save).toHaveBeenCalledOnce();
  expect(save).toHaveBeenCalledWith({ text: draft });
  await accessible();
  await userEvent.keyboard("{Escape}");
  const confirm = within(
    await screen.findByRole("dialog", { name: "Discard these changes?" }),
  );
  await userEvent.click(confirm.getByRole("button", { name: "Keep editing" }));
  expect(input).toHaveValue(draft);
  await userEvent.keyboard("{Escape}");
  await userEvent.click(
    await screen.findByRole("button", { name: "Discard changes" }),
  );
  expect(trigger).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(await screen.findByRole("textbox", { name: "New idea" })).toHaveValue(
    "",
  );
});

it("edits an idea and leaves the author's draft in place on failure", async () => {
  list();
  const patch = vi.fn();
  server.use(
    http.get(detailUrl, () => HttpResponse.json(idea)),
    http.patch(detailUrl, async ({ request }) => {
      patch(await request.json());
      return error(422, "validation_failed", "Invalid text", {
        errors: [{ field: "body.text", type: "value_error" }],
      });
    }),
  );
  await renderWithProviders({ path });
  await userEvent.click(await screen.findByRole("link", { name: "Edit idea" }));
  const dialog = await screen.findByRole("dialog");
  const input = await within(dialog).findByRole("textbox", {
    name: "Idea text",
  });
  fireEvent.change(input, { target: { value: "A revised draft." } });
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await within(dialog).findByRole("alert")).toBeVisible();
  expect(input).toHaveValue("A revised draft.");
  expect(patch).toHaveBeenCalledWith({
    text: "A revised draft.",
  });
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  await userEvent.click(
    await screen.findByRole("button", { name: "Discard changes" }),
  );
});

it("retries just the idea update after an unplaced node has been created", async () => {
  list();
  const invalidate = vi.spyOn(QueryClient.prototype, "invalidateQueries");
  const create = vi.fn();
  const patch = vi.fn();
  const node = {
    id: "00000000-0000-4000-8000-000000000006",
    title: idea.text,
    body: idea.text,
    pinned: false,
    state: "rough",
    parent_id: null,
    position: null,
    origin_item_id: null,
    revision: 1,
    children: [],
    created_at: project.created_at,
    updated_at: project.updated_at,
  } satisfies components["schemas"]["TreeNode"];
  server.use(
    http.post(outlineUrl, async ({ request }) => {
      create(await request.json());
      return HttpResponse.json(node, { status: 201 });
    }),
    http.patch<
      never,
      components["schemas"]["IdeaPatch"],
      Idea | { error: unknown }
    >(detailUrl, async ({ request }) => {
      patch(await request.json());
      return patch.mock.calls.length === 1
        ? error(500, "sample_failure", "Status could not be updated.")
        : HttpResponse.json<Idea>({ ...idea, status: "discarded" });
    }),
  );
  const page = await renderWithProviders({ path });
  await userEvent.click(
    await screen.findByRole("button", { name: "Turn into an unplaced node" }),
  );
  const dialog = await screen.findByRole("dialog");
  await userEvent.selectOptions(
    within(dialog).getByLabelText("Original idea"),
    "discarded",
  );
  await userEvent.click(
    within(dialog).getByRole("button", { name: "Create unplaced node" }),
  );
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    "The unplaced node was created.",
  );
  expect(within(dialog).getByRole("alert")).toHaveTextContent(
    "Status could not be updated.",
  );
  expect(create).toHaveBeenCalledWith({
    title: idea.text,
    body: idea.text,
    pinned: false,
    state: "rough",
    unplaced: true,
  });
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  await userEvent.click(
    screen.getByRole("button", { name: "Review conversion" }),
  );
  expect(
    await within(screen.getByRole("dialog")).findByRole("button", {
      name: "Retry idea update",
    }),
  ).toBeVisible();
  page.unmount();
  await renderWithProviders({ path });
  await userEvent.click(
    await screen.findByRole("button", { name: "Turn into an unplaced node" }),
  );
  await userEvent.click(
    within(await screen.findByRole("dialog")).getByRole("button", {
      name: "Retry idea update",
    }),
  );
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(create).toHaveBeenCalledOnce();
  expect(patch).toHaveBeenCalledTimes(2);
  expect(patch).toHaveBeenLastCalledWith({ status: "discarded" });
  expect(invalidate).toHaveBeenCalledWith({
    queryKey: [project.id, "outline"],
  });
  expect(invalidate).toHaveBeenCalledWith({ queryKey: [project.id, "ideas"] });
});

it("discards and brings back an idea, then deletes and restores it", async () => {
  list();
  let saved: Idea = idea;
  let deleted = false;
  server.use(
    http.get(ideasUrl, ({ request }) => {
      const params = new URL(request.url).searchParams;
      if (params.has("deleted")) {
        const result: Deleted[] = deleted
          ? [{ ...saved, deleted_at: project.updated_at }]
          : [];
        return HttpResponse.json(result);
      }
      const status = params.get("status");
      return HttpResponse.json<Idea[]>(
        !deleted && status === saved.status ? [saved] : [],
      );
    }),
    http.patch(detailUrl, async ({ request }) => {
      const patch =
        (await request.json()) as components["schemas"]["IdeaPatch"];
      saved = { ...saved, status: patch.status ?? saved.status };
      return HttpResponse.json<Idea>(saved);
    }),
    http.delete(detailUrl, () => {
      deleted = true;
      return new HttpResponse(null, { status: 204 });
    }),
    http.post(`${detailUrl}/restore`, () => {
      deleted = false;
      return HttpResponse.json<Idea>(saved);
    }),
  );
  await renderWithProviders({ path });
  await userEvent.click(await screen.findByRole("button", { name: "Discard" }));
  await screen.findByText("No kept ideas");
  await userEvent.click(screen.getByRole("button", { name: "Discarded" }));
  await userEvent.click(
    await screen.findByRole("button", { name: "Bring back" }),
  );
  await screen.findByText("No matching ideas");
  await userEvent.click(screen.getByRole("button", { name: "Kept" }));
  await userEvent.click(
    await screen.findByRole("button", { name: "Delete idea" }),
  );
  const confirm = await screen.findByRole("dialog");
  await userEvent.click(
    within(confirm).getByRole("button", { name: "Delete idea" }),
  );
  await screen.findByText("No kept ideas");
  await userEvent.click(screen.getByRole("link", { name: "Recently deleted" }));
  await userEvent.click(
    await screen.findByRole("button", { name: "Restore idea" }),
  );
  expect(await screen.findByText("No recently deleted ideas")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Kept" }));
  expect(await screen.findByText(idea.text)).toBeVisible();
});

it("reopens with the saved text and recovers an unsaved tag after leaving the page", async () => {
  const mount = vi.spyOn(QueryClient.prototype, "mount");
  list();
  let current = idea;
  let offline = false;
  const detail = vi.fn(() =>
    offline
      ? error(503, "unexpected", "Temporarily offline")
      : HttpResponse.json(current),
  );
  const writes = vi.fn();
  server.use(
    http.get(detailUrl, detail),
    http.patch(detailUrl, async ({ request }) => {
      const body = (await request.json()) as components["schemas"]["IdeaPatch"];
      writes(body);
      current = {
        ...current,
        text: body.text ?? current.text,
        tags: body.tags ?? current.tags,
      };
      return HttpResponse.json(current);
    }),
    http.get(ideasUrl, () => HttpResponse.json([current])),
  );
  const page = await renderWithProviders({ path });
  async function openEdit() {
    await userEvent.click(
      await screen.findByRole("link", { name: "Edit idea" }),
    );
    const input = await screen.findByRole("textbox", { name: "Idea text" });
    return { input, dialog: within(screen.getByRole("dialog")) };
  }
  const first = await openEdit();
  fireEvent.change(first.input, {
    target: { value: "A kite catches in a clock tower." },
  });
  await userEvent.click(first.dialog.getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  const second = await openEdit();
  expect(second.input).toHaveValue(current.text);
  expect(second.dialog.getByRole("button", { name: "Save" })).toBeDisabled();
  offline = true;
  await act(async () => {
    await (mount.mock.contexts[0] as QueryClient).invalidateQueries({
      queryKey: ideasKey.detail(project.id, idea.id),
      exact: true,
    });
  });
  fireEvent.change(second.dialog.getByRole("textbox", { name: "Tags" }), {
    target: { value: "tower" },
  });
  expect(second.input).toBeVisible();
  offline = false;
  page.unmount();
  await renderWithProviders({ path });
  const third = await openEdit();
  expect(third.dialog.getByText("Not saved")).toBeVisible();
  expect(third.dialog.getByRole("textbox", { name: "Tags" })).toHaveValue(
    "tower",
  );
  await userEvent.click(third.dialog.getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(writes.mock.calls).toEqual([
    [{ text: "A kite catches in a clock tower." }],
    [{ tags: ["roof", "tower"] }],
  ]);
});

it("waits for a fresh read on reopening and compares edited fields before PATCH", async () => {
  list();
  let current = idea;
  let release!: () => void;
  const reading = new Promise<void>((resolve) => {
    release = resolve;
  });
  let hold = false;
  let fail = false;
  const load = vi.fn(async () => {
    if (hold) await reading;
    return fail
      ? error(503, "unexpected", "Temporarily offline")
      : HttpResponse.json(current);
  });
  const patch = vi.fn(async ({ request }: { request: Request }) => {
    const body = (await request.json()) as components["schemas"]["IdeaPatch"];
    current = {
      ...current,
      text: body.text ?? current.text,
      tags: body.tags ?? current.tags,
    };
    return HttpResponse.json(current);
  });
  server.use(http.get(detailUrl, load), http.patch(detailUrl, patch));
  await renderWithProviders({ path });
  const user = userEvent.setup();
  await user.click(await screen.findByRole("link", { name: "Edit idea" }));
  await screen.findByRole("textbox", { name: "Idea text" });
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  hold = true;
  fail = true;
  current = { ...idea, text: "A newer copy from another window." };
  try {
    await user.click(await screen.findByRole("link", { name: "Edit idea" }));
    await vi.waitFor(() => expect(load).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("textbox", { name: "Idea text" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    release();
    expect(await screen.findByText("Temporarily offline")).toBeVisible();
    expect(screen.queryByRole("textbox", { name: "Idea text" })).toBeNull();
    fail = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    const input = await screen.findByRole("textbox", { name: "Idea text" });
    expect(input).toHaveValue(current.text);
    fireEvent.change(input, { target: { value: "My edited idea." } });
    current = {
      ...current,
      text: "The other window has saved again.",
      tags: ["new tag"],
    };
    await user.click(screen.getByRole("button", { name: "Save" }));
    const conflict = await screen.findByRole("dialog", {
      name: "This version has changed",
    });
    expect(within(conflict).getByText(current.text)).toBeVisible();
    expect(within(conflict).getByText("My edited idea.")).toBeVisible();
    expect(patch).not.toHaveBeenCalled();
    await user.click(
      within(conflict).getByRole("button", { name: "Keep my draft" }),
    );
    await vi.waitFor(() => expect(patch).toHaveBeenCalledOnce());
    await vi.waitFor(() =>
      expect(current).toMatchObject({
        text: "My edited idea.",
        tags: ["new tag"],
      }),
    );
  } finally {
    release();
  }
}, 30_000);

it.each(["discard", "leave"])(
  "sign-out never writes a manual idea edit after %s",
  async (decision) => {
    list();
    let current = idea;
    const write = vi.fn();
    server.use(
      http.get(detailUrl, () => HttpResponse.json(current)),
      http.patch(detailUrl, async ({ request }) => {
        write(await request.json());
        return HttpResponse.json(current);
      }),
      http.delete(
        url("/api/local/session"),
        () => new HttpResponse(null, { status: 204 }),
      ),
    );
    const page = await renderWithProviders({ path });
    await userEvent.click(
      await screen.findByRole("link", { name: "Edit idea" }),
    );
    const input = await screen.findByRole("textbox", { name: "Idea text" });
    fireEvent.change(input, {
      target: { value: "A sentence I only tried out." },
    });
    if (decision === "discard") {
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
      await userEvent.click(
        await screen.findByRole("button", { name: "Discard changes" }),
      );
    } else {
      page.unmount();
      await renderWithProviders({ path });
    }
    current = { ...current, text: "A newer sentence from a second window." };
    await userEvent.click(
      await screen.findByRole("button", { name: "Lock Inkstage" }),
    );
    const store = await getDraftStore();
    const scope = {
      accountId: account.id,
      projectId: project.id,
      resource: editResource,
      resourceId: idea.id,
    };
    if (decision === "leave") {
      const dialog = within(
        await screen.findByRole("dialog", {
          name: "Some drafts are still unsaved",
        }),
      );
      await userEvent.click(
        dialog.getByRole("button", { name: "Keep drafts and lock Inkstage" }),
      );
      expect(store.list(account.id, scope)).toHaveLength(1);
    } else {
      expect(store.list(account.id, scope)).toEqual([]);
    }
    await screen.findByRole("heading", {
      name: "Open Inkstage from its shortcut",
    });
    expect(write).not.toHaveBeenCalled();
  },
  30_000,
);

it("keeps capture text across views and remounts and reports a save that fails in trash", async () => {
  list([]);
  let fail: () => void = () => {};
  const pending = new Promise<void>((resolve) => {
    fail = resolve;
  });
  const save = vi.fn();
  server.use(
    http.post(ideasUrl, async ({ request }) => {
      save(await request.json());
      await pending;
      return error(422, "sample_failure", "The server refused this idea.");
    }),
  );
  const first = await renderWithProviders({ path });
  const input = await screen.findByRole("textbox", { name: "New idea" });
  fireEvent.change(input, {
    target: { value: "The observatory reopens at dawn." },
  });
  await userEvent.click(screen.getByRole("link", { name: "Recently deleted" }));
  await userEvent.click(screen.getByRole("button", { name: "Kept" }));
  expect(await screen.findByRole("textbox", { name: "New idea" })).toHaveValue(
    "The observatory reopens at dawn.",
  );
  first.unmount();
  await renderWithProviders({ path });
  expect(await screen.findByRole("textbox", { name: "New idea" })).toHaveValue(
    "The observatory reopens at dawn.",
  );
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await vi.waitFor(() => expect(save).toHaveBeenCalledOnce());
  await userEvent.click(screen.getByRole("link", { name: "Recently deleted" }));
  fail();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The server refused this idea.",
  );
  await userEvent.click(screen.getByRole("button", { name: "Kept" }));
  const recovered = await screen.findByRole("textbox", { name: "New idea" });
  expect(recovered).toHaveValue("The observatory reopens at dawn.");
  fireEvent.change(recovered, { target: { value: "" } });
});

it("ignores a repeated click when another idea moves under the pointer", async () => {
  const second = {
    ...idea,
    id: "00000000-0000-4000-8000-000000000007",
    text: "A bell rings across the orchard.",
  };
  list([idea, second]);
  let rows = [idea, second];
  const patch = vi.fn();
  server.use(
    http.get(ideasUrl, () => HttpResponse.json(rows)),
    http.patch(`${ideasUrl}/:id`, ({ params }) => {
      patch(params.id);
      rows = rows.filter((row) => row.id !== params.id);
      return HttpResponse.json({ ...idea, status: "discarded" });
    }),
  );
  await renderWithProviders({ path });
  const first = await screen.findByText(idea.text);
  const removed = waitForElementToBeRemoved(first);
  const mouse = { detail: 1, clientX: 650, clientY: 400 };
  function clickAt(target: HTMLElement, timeStamp: number, detail = 1) {
    const event = createEvent.click(target, { ...mouse, detail });
    Object.defineProperty(event, "timeStamp", { value: timeStamp });
    fireEvent(target, event);
  }
  clickAt(
    within(first.closest("li")!).getByRole("button", { name: "Discard" }),
    1000,
  );
  await removed;
  clickAt(screen.getByRole("button", { name: "Discard" }), 1300);
  clickAt(screen.getByRole("button", { name: "Discard" }), 1400, 2);
  const remaining = screen.getByText(second.text);
  expect(remaining).toBeVisible();
  const lastRemoved = waitForElementToBeRemoved(remaining);
  fireEvent.click(screen.getByRole("button", { name: "Discard" }), {
    detail: 0,
  });
  await lastRemoved;
  expect(patch.mock.calls).toEqual([[idea.id], [second.id]]);
});
