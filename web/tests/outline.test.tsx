// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/outline/outline.route";
import { nodeScope } from "../src/features/outline/outline-data";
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

type Detail = components["schemas"]["NodeDetail"];
type Tree = components["schemas"]["OutlineTree"];
type Patch = components["schemas"]["OutlinePatchRequest"];
const root = `/p/${project.id}`;
const endpoint = url(`/api/projects/${project.id}/outline/nodes`);
const first: Detail = {
  id: "sample-first",
  revision: 1,
  title: "Sample first node",
  body: "First sample body",
  purpose: "Sample purpose",
  parent_id: null,
  origin_item_id: null,
  position: 1,
  entities: [{ id: "sample-card", name: "Sample card", kind: "place" }],
  state: "rough",
  pinned: false,
  created_at: "2025-01-01T00:00:00Z",
  updated_at: "2025-01-01T00:00:00Z",
};
const second: Detail = {
  ...first,
  id: "sample-second",
  title: "Sample second node",
  position: null,
};
const outline: Tree = {
  tree: [{ ...first, children: [] }],
  unplaced: [{ ...second, children: [] }],
};

function mockOutline(tree = outline) {
  mockProject();
  server.use(
    http.get(endpoint, () => HttpResponse.json<Tree>(tree)),
    http.get(`${endpoint}/${first.id}`, () => HttpResponse.json<Detail>(first)),
    http.get(`${endpoint}/${second.id}`, () =>
      HttpResponse.json<Detail>(second),
    ),
  );
}

useTestServer();
afterEach(() => sessionStorage.clear());

it.each(["blur", "close", "reopen"])(
  "sends a waiting edit on %s without another keystroke",
  async (event) => {
    mockOutline();
    const text = "Finish this before moving on.";
    const store = await getDraftStore();
    const scope = nodeScope(account.id, project.id, first.id);
    const save = vi.fn(async ({ request }: { request: Request }) => {
      expect(await request.json()).toEqual({ body: text, revision: 1 });
      return HttpResponse.json<Detail>({ ...first, body: text, revision: 2 });
    });
    server.use(http.patch(`${endpoint}/${first.id}`, save));
    if (event === "reopen") {
      store.write(scope, 1, first.title, {
        body: text,
      });
    }
    const { unmount } = await renderWithProviders({
      path: `${root}?node=${first.id}`,
    });
    const body = await screen.findByRole("textbox", { name: "Body" });
    if (event !== "reopen") {
      fireEvent.change(body, { target: { value: text } });
      expect(
        screen.getByRole("treeitem", { name: /Sample first node.*Not saved/ }),
      ).toBeVisible();
      if (event === "close") unmount();
      else
        fireEvent.blur(body, {
          relatedTarget: screen.getByLabelText("Purpose"),
        });
    }
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1), {
      timeout: 5000,
    });
    await waitFor(() => expect(store.list(account.id, scope)).toEqual([]));
  },
);

it("shows load and load failure in the outline region", async () => {
  mockProject();
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.get(endpoint, async () => {
      await gate;
      return error(500, "server_error", "Outline could not load");
    }),
  );
  const { container } = await renderWithProviders({ path: root });
  expect(await screen.findByRole("status", { name: "Loading…" })).toBeVisible();
  release();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Outline could not load",
  );
  await accessible(container);
});

it("offers only the first-node action in an empty outline", async () => {
  mockOutline({ tree: [], unplaced: [] });
  const { container } = await renderWithProviders({ path: root });
  expect(
    await screen.findByRole("heading", { name: "Start your outline" }),
  ).toBeVisible();
  await accessible(container);
  await userEvent.click(
    screen.getByRole("button", { name: "Add the first node" }),
  );
  expect(screen.getByRole("dialog")).toBeVisible();
});

it("shows the unplaced list and cards and keeps the draft and tree focus across selection", async () => {
  mockOutline();
  server.use(
    http.patch(`${endpoint}/${first.id}`, () =>
      error(422, "validation_failed", "The title was rejected", {
        errors: [{ field: "body.title", type: "too_short" }],
      }),
    ),
  );
  const { container } = await renderWithProviders({
    path: `${root}?node=${first.id}`,
  });
  const title = await screen.findByRole("textbox", { name: "Title" });
  await accessible(container);
  expect(screen.getByText("Sample card")).toBeInTheDocument();
  fireEvent.change(title, { target: { value: "My unsubmitted title" } });
  const unplaced = within(
    screen.getByRole("tree", { name: "Unplaced" }),
  ).getByRole("treeitem");
  await userEvent.click(unplaced);
  await waitFor(() =>
    expect(screen.getByRole("textbox", { name: "Title" })).toHaveValue(
      second.title,
    ),
  );
  expect(unplaced).toHaveFocus();
  const placed = within(
    screen.getByRole("tree", { name: "Placed nodes" }),
  ).getByRole("treeitem");
  await userEvent.click(placed);
  await waitFor(() =>
    expect(screen.getByRole("textbox", { name: "Title" })).toHaveValue(
      "My unsubmitted title",
    ),
  );
  expect(placed).toHaveFocus();
});

it("does not save during IME and uses the loaded revision on save", async () => {
  mockOutline();
  const run = vi.fn(async ({ request }: { request: Request }) => {
    const body = (await request.json()) as Patch;
    expect(body.revision).toBe(1);
    return HttpResponse.json<Detail>({
      ...first,
      ...body,
      title: first.title,
      state: first.state,
      pinned: first.pinned,
      revision: 2,
    });
  });
  server.use(http.patch<never, Patch>(`${endpoint}/${first.id}`, run));
  await renderWithProviders({ path: `${root}?node=${first.id}` });
  const body = await screen.findByRole("textbox", { name: "Body" });
  fireEvent.compositionStart(body);
  fireEvent.change(body, { target: { value: "Edited sample" } });
  fireEvent.keyDown(body, { key: "s", ctrlKey: true, isComposing: true });
  expect(run).not.toHaveBeenCalled();
  fireEvent.compositionEnd(body);
  fireEvent.keyDown(body, { key: "s", ctrlKey: true });
  await waitFor(() => expect(run).toHaveBeenCalledOnce());
});

it("keeps 2,000 rows keyboard navigable", async () => {
  mockOutline({
    tree: Array.from({ length: 2_000 }, (_, index) => ({
      ...first,
      id: `sample-${index}`,
      title: `Sample ${index}`,
      children: [],
    })),
    unplaced: [],
  });
  await renderWithProviders({ path: `${root}?node=${first.id}` });
  const tree = await screen.findByRole("tree", { name: "Placed nodes" });
  const rows = tree.querySelectorAll<HTMLElement>('[role="treeitem"]');
  expect(rows).toHaveLength(2000);
  rows[0]?.focus();
  if (rows[0]) fireEvent.keyDown(rows[0], { key: "End" });
  expect(rows[1999]).toHaveFocus();
});

it("shows a rejected save beside its field without losing the draft", async () => {
  mockOutline();
  const save = vi.fn(() =>
    error(422, "validation_failed", "Please check the title", {
      errors: [{ field: "body.title", type: "too_short" }],
    }),
  );
  server.use(http.patch(`${endpoint}/${first.id}`, save));
  const { container } = await renderWithProviders({
    path: `${root}?node=${first.id}`,
  });
  const title = await screen.findByRole("textbox", { name: "Title" });
  fireEvent.change(title, { target: { value: "" } });
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(title).toHaveAttribute("aria-invalid", "true"));
  expect(title).toHaveValue("");
  expect(screen.getAllByText(/Enter a title/u).length).toBeGreaterThan(0);
  expect(save).toHaveBeenCalledOnce();
  await accessible(container);
});

it.each(["pointer", "keyboard"])(
  "discards an edited field without saving on %s activation",
  async (method) => {
    mockOutline();
    const save = vi.fn(() => HttpResponse.json(first));
    server.use(http.patch(`${endpoint}/${first.id}`, save));
    const user = userEvent.setup();
    await renderWithProviders({ path: `${root}?node=${first.id}` });
    const body = await screen.findByRole("textbox", { name: "Body" });
    body.focus();
    fireEvent.change(body, {
      target: { value: "This edit must be discarded." },
    });
    const discard = screen.getByRole("button", { name: "Discard draft" });
    if (method === "keyboard") {
      discard.focus();
      await user.keyboard("{Enter}");
    } else await user.click(discard);
    expect(body).toHaveValue(first.body);
    expect(save).not.toHaveBeenCalled();
  },
);

it("keeps a failed write visible in the tree and links back to the unsaved text", async () => {
  mockOutline();
  server.use(
    http.patch(`${endpoint}/${first.id}`, () =>
      error(422, "validation_failed", "The write was rejected."),
    ),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: `${root}?node=${first.id}` });
  const body = await screen.findByRole("textbox", { name: "Body" });
  fireEvent.change(body, { target: { value: "Keep this rejected draft." } });
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(
    await screen.findByRole("treeitem", {
      name: /Sample first node.*Not saved/,
    }),
  ).toBeVisible();
  await user.click(
    screen.getByRole("treeitem", { name: /Sample second node/ }),
  );
  await user.click(
    await screen.findByRole("button", {
      name: "Not saved · Sample first node",
    }),
  );
  await waitFor(() =>
    expect(screen.getByRole("textbox", { name: "Body" })).toHaveValue(
      "Keep this rejected draft.",
    ),
  );
});
