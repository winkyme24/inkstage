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

it.each([300, 700, 2500])(
  "saves text typed during a %ims move at the confirmed revision",
  async (milliseconds) => {
    let current = { ...second, position: 2 };
    let requestStarted!: () => void;
    const started = new Promise<void>((resolve) => {
      requestStarted = resolve;
    });
    let allowResponse!: () => void;
    const ready = new Promise<void>((resolve) => {
      allowResponse = resolve;
    });
    const revisions: number[] = [];
    mockProject();
    server.use(
      http.get(endpoint, () =>
        HttpResponse.json<Tree>({
          tree: (current.position === 2
            ? [first, current]
            : [current, first]
          ).map((node) => ({ ...node, children: [] })),
          unplaced: [],
        }),
      ),
      http.get(`${endpoint}/${second.id}`, () => HttpResponse.json(current)),
      http.post(`${endpoint}/${second.id}/move`, async () => {
        requestStarted();
        await ready;
        await new Promise((resolve) => setTimeout(resolve, milliseconds));
        current = { ...current, position: 0, revision: 2 };
        return HttpResponse.json(current);
      }),
      http.patch(`${endpoint}/${second.id}`, async ({ request }) => {
        const patch = (await request.json()) as Patch;
        revisions.push(patch.revision);
        if (patch.revision !== current.revision)
          return error(409, "revision_conflict", "The node changed");
        current = { ...current, body: patch.body ?? "", revision: 3 };
        return HttpResponse.json(current);
      }),
    );
    await renderWithProviders({ path: `${root}?node=${second.id}` });
    const body = await screen.findByRole("textbox", { name: "Body" });
    const row = screen.getByRole("treeitem", { name: /Sample second node/u });
    row.focus();
    fireEvent.keyDown(row, { key: "ArrowUp", altKey: true });
    await started;
    body.focus();
    fireEvent.change(body, { target: { value: "Edit while moving" } });
    allowResponse();

    await screen.findByText(
      "Node moved. Press Alt and the opposite arrow to undo.",
      {},
      { timeout: 7000 },
    );
    expect(body).toHaveFocus();
    await waitFor(() => expect(revisions).toEqual([2]), { timeout: 7000 });
    expect(current.body).toBe("Edit while moving");
    expect(body).toHaveValue("Edit while moving");
    expect(screen.queryByRole("dialog")).toBeNull();
  },
  20000,
);

it("moves once per quick shortcut using the refreshed sibling order", async () => {
  const third = {
    ...first,
    id: "sample-third",
    title: "Sample third node",
    position: 3,
  };
  const neighbor = { ...second, position: 2 };
  let current = third;
  const moves: (string | null | undefined)[] = [];
  mockProject();
  server.use(
    http.get(endpoint, () =>
      HttpResponse.json<Tree>({
        tree: [first, neighbor, current]
          .sort((left, right) => left.position! - right.position!)
          .map((node) => ({ ...node, children: [] })),
        unplaced: [],
      }),
    ),
    http.get(`${endpoint}/${third.id}`, () => HttpResponse.json(current)),
    http.post(`${endpoint}/${third.id}/move`, async ({ request }) => {
      const move =
        (await request.json()) as components["schemas"]["OutlineMoveRequest"];
      moves.push(move.before_id);
      current = {
        ...current,
        position: current.position - 1.5,
        revision: current.revision + 1,
      };
      return HttpResponse.json(current);
    }),
  );
  await renderWithProviders({ path: `${root}?node=${third.id}` });
  await screen.findByRole("textbox", { name: "Body" });
  const row = screen.getByRole("treeitem", { name: /Sample third node/u });
  row.focus();
  fireEvent.keyDown(row, { key: "ArrowUp", altKey: true });
  fireEvent.keyDown(row, { key: "ArrowUp", altKey: true });
  await waitFor(() => expect(moves).toEqual([second.id, first.id]));
});

it("keeps the tree steady during composition and labels an active filter", async () => {
  mockOutline();
  await renderWithProviders({ path: root });
  await userEvent.click(await screen.findByRole("button", { name: "Filter" }));
  const filter = screen.getByRole("searchbox", { name: "Find text" });
  fireEvent.compositionStart(filter);
  fireEvent.change(filter, { target: { value: "某个片段" } });
  expect(screen.queryByText("No nodes match these filters.")).toBeNull();
  fireEvent.compositionEnd(filter);
  expect(
    await screen.findByText("No nodes match these filters."),
  ).toBeVisible();
  const toggle = screen.getByRole("button", { name: "Filter (active)" });
  await userEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
});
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

it("offers only edited fields when a newer version also changed other fields", async () => {
  mockOutline();
  let current = first;
  server.use(
    http.get(`${endpoint}/${first.id}`, () => HttpResponse.json(current)),
    http.patch(`${endpoint}/${first.id}`, () => {
      current = { ...first, body: "Other body", state: "fixed", revision: 2 };
      return error(409, "revision_conflict", "The node changed");
    }),
  );
  await renderWithProviders({ path: `${root}?node=${first.id}` });
  fireEvent.change(await screen.findByRole("textbox", { name: "Body" }), {
    target: { value: "My body" },
  });
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  const dialog = await screen.findByRole("dialog", { name: /Two versions of/ });
  expect(within(dialog).getByText("My body")).toBeVisible();
  expect(within(dialog).getByText("Other body")).toBeVisible();
  expect(
    within(dialog).queryByText("State", { exact: true }),
  ).not.toBeInTheDocument();
});

it("rebases a draft with an unknown save outcome after a confirmed move", async () => {
  mockOutline();
  const store = await getDraftStore();
  const scope = nodeScope(account.id, project.id, first.id);
  const text = "An edit whose reply was lost";
  store.write(scope, first.revision, first.title, { body: text }, true);
  let current = first;
  const move = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toMatchObject({ revision: 1 });
    current = { ...current, revision: 2 };
    return HttpResponse.json(current);
  });
  const write = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({ body: text, revision: 2 });
    current = { ...current, body: text, revision: 3 };
    return HttpResponse.json(current);
  });
  server.use(
    http.get(`${endpoint}/${first.id}`, () => HttpResponse.json(current)),
    http.post(`${endpoint}/${first.id}/move`, move),
    http.patch(`${endpoint}/${first.id}`, write),
  );
  await renderWithProviders({ path: `${root}?node=${first.id}` });
  expect(await screen.findByRole("textbox", { name: "Body" })).toHaveValue(
    text,
  );
  await userEvent.click(screen.getByRole("button", { name: "Node actions" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Move node" }));
  const dialog = screen.getByRole("dialog", { name: "Move node" });
  await userEvent.selectOptions(
    within(dialog).getByRole("combobox", { name: "Destination" }),
    "$root",
  );
  await userEvent.click(
    within(dialog).getByRole("button", { name: "Move node" }),
  );
  await waitFor(() => expect(dialog).not.toBeInTheDocument());
  expect(move).toHaveBeenCalledTimes(1);
  expect(write).not.toHaveBeenCalled();
  expect(store.list(account.id, scope)[0]).toMatchObject({
    revision: 2,
    retryRequired: true,
  });
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(store.list(account.id, scope)).toEqual([]));
  expect(write).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("saves text before requesting a move and reports a later stale revision", async () => {
  mockOutline();
  let saved = first;
  const writes: number[] = [];
  const move = vi.fn(async ({ request }: { request: Request }) => {
    const body = (await request.json()) as { revision: number };
    writes.push(body.revision);
    return error(409, "revision_conflict", "The node changed");
  });
  server.use(
    http.get(`${endpoint}/${first.id}`, () => HttpResponse.json(saved)),
    http.patch(`${endpoint}/${first.id}`, async ({ request }) => {
      const patch = (await request.json()) as Patch;
      writes.push(patch.revision);
      saved = { ...first, body: patch.body ?? first.body, revision: 2 };
      return HttpResponse.json(saved);
    }),
    http.post(`${endpoint}/${first.id}/move`, move),
  );
  await renderWithProviders({ path: `${root}?node=${first.id}` });
  const body = await screen.findByRole("textbox", { name: "Body" });
  fireEvent.compositionStart(body);
  fireEvent.change(body, { target: { value: "My unsaved body" } });

  await userEvent.click(screen.getByRole("button", { name: "Node actions" }));
  await userEvent.click(screen.getByRole("menuitem", { name: "Move node" }));
  const dialog = screen.getByRole("dialog", { name: "Move node" });
  await userEvent.selectOptions(
    within(dialog).getByRole("combobox", { name: "Destination" }),
    "$root",
  );
  await userEvent.click(
    within(dialog).getByRole("button", { name: "Move node" }),
  );
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    "This node changed in another window",
  );
  expect(writes).toEqual([1, 2]);
  await userEvent.click(
    within(dialog).getByRole("button", { name: "Move node" }),
  );
  expect(move).toHaveBeenCalledOnce();
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(body).toHaveValue("My unsaved body");
});

it.each([
  ["outline_too_deep", "The outline can be at most four levels deep."],
  ["reference_missing", "The node or its destination is gone."],
])(
  "explains %s and refreshes destinations in the same dialog",
  async (type, message) => {
    mockOutline();
    const target = {
      ...first,
      id: "another-node",
      title: "Other scene",
      position: 2,
      children: [],
    };
    let available = true;
    server.use(
      http.get(endpoint, () =>
        HttpResponse.json<Tree>({
          ...outline,
          tree: available ? [...outline.tree, target] : outline.tree,
        }),
      ),
      http.post(`${endpoint}/${first.id}/move`, () => {
        available = false;
        return error(422, "validation_failed", "Invalid request", {
          errors: [{ field: "body.parent_id", type }],
        });
      }),
    );
    await renderWithProviders({ path: `${root}?node=${first.id}` });
    await userEvent.click(
      await screen.findByRole("button", { name: "Node actions" }),
    );
    await userEvent.click(screen.getByRole("menuitem", { name: "Move node" }));
    const dialog = screen.getByRole("dialog", { name: "Move node" });
    await userEvent.selectOptions(
      within(dialog).getByRole("combobox", { name: "Destination" }),
      target.id,
    );
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Move node" }),
    );
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(message);
    await waitFor(() =>
      expect(
        within(dialog).queryByRole("option", { name: target.title }),
      ).not.toBeInTheDocument(),
    );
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

it("makes adding the first node primary without a usable model key", async () => {
  mockOutline({ tree: [], unplaced: [] });
  const add = vi.fn(() => HttpResponse.json(first, { status: 201 }));
  server.use(
    http.post(endpoint, add),
    http.get(url("/api/assist/tools"), () =>
      HttpResponse.json<components["schemas"]["ToolOutput"][]>([
        {
          tool: "import_outline",
          ready: false,
          tier: "fast",
          anchors: ["project"],
        },
      ]),
    ),
  );
  const { container } = await renderWithProviders({ path: root });
  expect(
    await screen.findByRole("heading", { name: project.name, level: 1 }),
  ).toBeVisible();
  expect(
    screen.queryByRole("heading", { name: "Involved cards" }),
  ).not.toBeInTheDocument();
  expect(
    container.querySelectorAll('main img[src="/assets/lighthouse.svg"]'),
  ).toHaveLength(1);
  await accessible(container);
  const addFirst = screen.getByRole("button", { name: "Add the first node" });
  expect(addFirst.className).toMatch(/primaryAction/u);
  expect(
    screen.getByRole("button", { name: "Import outline" }).className,
  ).toMatch(/quietAction/u);
  await userEvent.click(addFirst);
  const dialog = screen.getByRole("dialog");
  const title = within(dialog).getByRole("textbox", { name: "Title" });
  await waitFor(() => expect(title).toHaveFocus());
  fireEvent.change(title, { target: { value: "河口的灯" } });
  fireEvent.compositionStart(title);
  expect(fireEvent.keyDown(title, { key: "Enter", isComposing: true })).toBe(
    false,
  );
  fireEvent.submit(title.closest("form")!);
  expect(add).not.toHaveBeenCalled();
  fireEvent.compositionEnd(title);
  await userEvent.keyboard("{Enter}");
  await waitFor(() => expect(add).toHaveBeenCalledOnce());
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

it("saves after IME and keeps the confirmed revision when an older read is cached", async () => {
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
  await screen.findByText("Saved");
  await userEvent.click(
    within(screen.getByRole("tree", { name: "Unplaced" })).getByRole(
      "treeitem",
    ),
  );
  await waitFor(() =>
    expect(screen.getByRole("textbox", { name: "Title" })).toHaveValue(
      second.title,
    ),
  );
  await userEvent.click(
    within(screen.getByRole("tree", { name: "Placed nodes" })).getByRole(
      "treeitem",
    ),
  );
  expect(await screen.findByRole("textbox", { name: "Body" })).toHaveValue(
    "Edited sample",
  );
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
    const dialog = within(await screen.findByRole("dialog"));
    expect(body).toHaveValue("This edit must be discarded.");
    await user.click(dialog.getByRole("button", { name: "Discard draft" }));
    expect(body).toHaveValue(first.body);
    await waitFor(() => expect(body).toHaveFocus());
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
