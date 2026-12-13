// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";
import type { components } from "../src/api/schema";
import "../src/features/outline/outline.route";
import { runPollInterval } from "../src/shared/useRunPoller";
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
import { instant, item, option, runDetail, tools } from "./support/assist";

type Schema = components["schemas"];
const root = "/p/" + project.id;
const outlinePath = url("/api/projects/" + project.id + "/outline/nodes");
const toolsPath = url("/api/assist/tools");
const runsPath = url("/api/projects/" + project.id + "/assist/runs");
const node: Schema["NodeDetail"] = {
  id: "sample-node",
  title: "The lantern quay",
  revision: 1,
  created_at: instant,
  updated_at: instant,
  body: "A loose rope knocks on the pier.",
  entities: [],
  parent_id: null,
  origin_item_id: null,
  pinned: false,
  position: 1,
  purpose: null,
  state: "rough",
};

function mount() {
  mockProject();
  server.use(
    http.get(outlinePath, () =>
      HttpResponse.json<Schema["OutlineTree"]>({
        tree: [{ ...node, children: [] }],
        unplaced: [],
      }),
    ),
    http.get(outlinePath + "/" + node.id, () => HttpResponse.json(node)),
    http.get(toolsPath, () => HttpResponse.json(tools)),
    http.get(url("/api/projects/" + project.id + "/assist/adoptions"), () =>
      HttpResponse.json<Schema["AdoptionEntry"][]>([]),
    ),
  );
}

useTestServer();

it("shows blocked tools with reasons and starts an explicitly requested tool", async () => {
  mount();
  const queued = runDetail(project.id, {
    status: "queued",
    step: null,
    items: [],
  });
  const start = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toMatchObject({
      tool: "free_question",
      anchor: { node_id: node.id },
      input: { question: "Will the ferry return?", want_options: true },
      options: { auto_context: true, second_review: false },
    });
    return HttpResponse.json(queued, { status: 202 });
  });
  server.use(
    http.get(toolsPath, () =>
      HttpResponse.json<Schema["ToolOutput"][]>([
        ...tools,
        {
          tool: "scene_approaches",
          ready: true,
          tier: "strong",
          anchors: ["scene"],
        },
        {
          tool: "scene_write",
          ready: true,
          tier: "strong",
          anchors: ["scene"],
        },
      ]),
    ),
    http.post(runsPath, start),
    http.get(runsPath + "/" + queued.id, () => HttpResponse.json(queued)),
  );
  const user = userEvent.setup();
  const { container } = await renderWithProviders({
    path: root + "?node=" + node.id,
  });
  await user.click(await screen.findByRole("button", { name: /^Help$/ }));
  const menu = await screen.findByRole("group", { name: "Tools" });
  expect(
    within(menu).getByRole("button", {
      name: "Bridge",
      description: /start a stretch here.*end the stretch here/i,
    }),
  ).toHaveAttribute("aria-disabled", "true");
  expect(
    within(menu).queryByRole("button", { name: "Write scene" }),
  ).toBeNull();
  expect(
    within(menu).queryByRole("button", { name: "Plan approaches" }),
  ).toBeNull();
  expect(
    within(menu).getByRole("button", {
      name: "Ground emotion",
      description: /give this node a purpose/i,
    }),
  ).toHaveAttribute("aria-disabled", "true");
  expect(
    within(menu).getByRole("button", { name: /paste an outline/i }),
  ).toHaveAttribute("aria-disabled", "true");
  await accessible(container);
  const first = within(menu).getAllByRole("button")[0]!;
  first.focus();
  await user.keyboard("{ArrowDown}");
  expect(within(menu).getAllByRole("button")[1]).toHaveFocus();
  first.focus();
  await user.keyboard("{Enter}");
  const input = await screen.findByLabelText("Your question");
  await waitFor(() => expect(input).toBeEnabled());
  fireEvent.change(input, { target: { value: "Will the ferry return?" } });
  await user.click(screen.getByLabelText("Also suggest options"));
  await accessible(container);
  await user.click(screen.getByRole("button", { name: /^Start$/ }));
  await waitFor(() => expect(start).toHaveBeenCalledTimes(1));
  expect(await screen.findByText("Queued", { exact: true })).toBeVisible();
}, 30_000);

it("retains typed input after an uncertain start and never repeats it automatically", async () => {
  mount();
  const start = vi.fn(() => HttpResponse.error());
  server.use(http.post(runsPath, start));
  const user = userEvent.setup();
  const { container } = await renderWithProviders({
    path: root + "?help=start&tool=free_question",
  });
  const input = await screen.findByLabelText("Your question");
  await waitFor(() => expect(input).toBeEnabled());
  await user.type(input, "Who lit the lantern?");
  await user.click(screen.getByRole("button", { name: /^Start$/ }));
  expect(
    await screen.findByText(/request may have started a run/i),
  ).toBeVisible();
  expect(input).toHaveValue("Who lit the lantern?");
  expect(start).toHaveBeenCalledTimes(1);
  await accessible(container);
  await user.click(screen.getByRole("button", { name: "Back to help" }));
  await user.click(screen.getByRole("button", { name: "Back to the outline" }));
  await user.click(await screen.findByRole("button", { name: /^Help$/ }));
  expect(start).toHaveBeenCalledTimes(1);
});

it("keeps a refused request in the draft without calling it uncertain", async () => {
  mount();
  const start = vi.fn(() =>
    error(429, "assist.too_many_runs", "Two help runs are already active."),
  );
  server.use(http.post(runsPath, start));
  const user = userEvent.setup();
  await renderWithProviders({ path: root + "?help=start&tool=free_question" });
  const input = await screen.findByLabelText("Your question");
  await waitFor(() => expect(input).toBeEnabled());
  fireEvent.change(input, { target: { value: "Who rang the bell?" } });
  await user.click(screen.getByRole("button", { name: /^Start$/u }));
  expect(
    await screen.findByText("Two help runs are already active."),
  ).toBeVisible();
  expect(screen.queryByText(/request may have started a run/i)).toBeNull();
  expect(input).toHaveValue("Who rang the bell?");
});

it("explains a disappeared stretch when starting again", async () => {
  mount();
  const run = runDetail(project.id, {
    tool: "bridge",
    anchor: { after_id: node.id, before_id: "missing" },
    input: { note: "Keep the bell in the fog." },
    items: [],
  });
  server.use(http.get(runsPath + "/" + run.id, () => HttpResponse.json(run)));
  const user = userEvent.setup();
  await renderWithProviders({ path: root + "?run=" + run.id });
  await user.click(
    await screen.findByRole("button", { name: "Set up another run" }),
  );
  expect(await screen.findByText(/choose its ends again/i)).toBeVisible();
  expect(screen.queryByRole("button", { name: /^Start$/u })).toBeNull();
});

it("carries the previous question to a new request", async () => {
  mount();
  const run = runDetail(project.id, {
    input: { question: "Who knows the tide?", want_options: true },
    items: [],
  });
  server.use(http.get(runsPath + "/" + run.id, () => HttpResponse.json(run)));
  const user = userEvent.setup();
  await renderWithProviders({ path: root + "?run=" + run.id });
  await user.click(
    await screen.findByRole("button", { name: "Set up another run" }),
  );
  expect(
    await screen.findByRole("textbox", { name: "Your question" }),
  ).toHaveValue("Who knows the tide?");
  expect(
    screen.getByRole("checkbox", { name: "Also suggest options" }),
  ).toBeChecked();
});

it("shows the server's place validation reason instead of a generic error", async () => {
  mount();
  server.use(
    http.post(runsPath, () =>
      error(422, "validation_failed", "Invalid request.", {
        errors: [{ field: "body.anchor.node_id", type: "reference_missing" }],
      }),
    ),
  );
  const user = userEvent.setup();
  await renderWithProviders({
    path: root + `?node=${node.id}&help=start&tool=flesh_out`,
  });
  const start = await screen.findByRole("button", { name: /^Start$/u });
  await waitFor(() => expect(start).toBeEnabled());
  await user.click(start);
  expect(
    await screen.findByText(/no longer belongs in this place/u),
  ).toBeVisible();
  expect(screen.queryByText("Invalid request.")).toBeNull();
});

it("loads an open run, shows all reasons, and leaves the note when its save fails", async () => {
  mount();
  const run = runDetail(project.id, {
    partial: true,
    input: { question: "Will the ferry return?" },
  });
  const patch = vi.fn(() =>
    error(422, "validation_error", "The note could not be saved."),
  );
  server.use(
    http.get(runsPath + "/" + run.id, () => HttpResponse.json(run)),
    http.patch(runsPath + "/" + run.id + "/items/" + run.items[0]!.id, patch),
  );
  const user = userEvent.setup();
  const { container } = await renderWithProviders({
    path: root + "?run=" + run.id,
  });
  expect(await screen.findByText("Succeeded in part")).toBeVisible();
  expect(screen.getByText(/0\.004210003/)).toBeVisible();
  for (const text of [
    option.holds_because,
    ...option.draws_on,
    ...option.does,
    ...option.sets_up,
    option.costs,
    ...option.conflicts_with,
  ]) {
    expect(screen.getAllByText(text)[0]).toBeVisible();
  }
  expect(screen.queryByRole("button", { name: /^Adopt$/u })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Record" }));
  const dialog = await screen.findByRole("dialog", {
    name: "Record this result",
  });
  const input = within(dialog).getByRole("textbox", { name: "Note" });
  await waitFor(() => expect(input).toBeEnabled());
  await user.type(input, "Ask about the watchman.");
  await user.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("The note could not be saved.")).toBeVisible();
  expect(input).toHaveValue("Ask about the watchman.");
  expect(patch).toHaveBeenCalledTimes(1);
  await accessible(container);
});

it("shows a finding with a selectable node and explains a terminal interruption", async () => {
  mount();
  const run = runDetail(project.id, {
    status: "interrupted",
    tool: "stress_test",
    items: [
      item("sample-run", {
        kind: "finding",
        state: "ignored",
        content: {
          check: "logic",
          severity: "hard",
          node_ids: [node.id],
          problem: "Nothing lights the quay.",
          suggestion: "Put the lantern in the first beat.",
        } satisfies Schema["FindingContent"],
      }),
    ],
  });
  server.use(http.get(runsPath + "/" + run.id, () => HttpResponse.json(run)));
  const user = userEvent.setup();
  const { container } = await renderWithProviders({
    path: root + "?run=" + run.id,
  });
  expect(await screen.findByText(/program restarted/)).toBeVisible();
  expect(screen.getByText("Nothing lights the quay.")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Record" }).parentElement,
  ).toHaveTextContent("Ignored");
  await user.click(screen.getByRole("button", { name: node.title }));
  expect(
    screen.getByRole("treeitem", { name: new RegExp(node.title) }),
  ).toHaveAttribute("aria-selected", "true");
  await accessible(container);
});

it("stages a valid decision and note together and keeps adoption read-only", async () => {
  mount();
  const run = runDetail(project.id, {
    items: [
      item("sample-run", { id: "finding", kind: "finding" }),
      item("sample-run", { id: "question", kind: "question" }),
      item("sample-run", { id: "verdict", kind: "verdict" }),
      item("sample-run", { id: "answer", kind: "answer" }),
      item("sample-run", { id: "proposal", kind: "proposal", state: "picked" }),
      item("sample-run", {
        id: "option",
        kind: "option",
        adoption_id: "adoption",
      }),
    ],
  });
  const patch = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({ state: "fixed", note: "Checked." });
    const updated = item(run.id, {
      ...run.items[0],
      state: "fixed",
      note: "Checked.",
    });
    run.items[0] = updated;
    return HttpResponse.json(updated);
  });
  server.use(
    http.get(runsPath + "/" + run.id, () => HttpResponse.json(run)),
    http.patch(runsPath + "/" + run.id + "/items/finding", patch),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: root + "?run=" + run.id });
  const buttons = await screen.findAllByRole("button", { name: "Record" });
  expect(screen.getAllByText("Adopted")).toHaveLength(1);
  const choices = [
    ["open", "ignored", "fixed"],
    ["open", "answered"],
    [],
    ["open", "dismissed"],
    ["open", "dismissed"],
    [],
  ];
  for (const [index, button] of buttons.entries()) {
    await user.click(button);
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog)
        .queryAllByRole<HTMLOptionElement>("option")
        .map(({ value }) => value),
    ).toEqual(choices[index]);
    if (index === 0) {
      const state = within(dialog).getByRole("combobox", { name: "Decision" });
      await waitFor(() => expect(state).toBeEnabled());
      await user.selectOptions(state, "fixed");
      fireEvent.change(within(dialog).getByRole("textbox", { name: "Note" }), {
        target: { value: "Checked." },
      });
    }
    if (index === 5) expect(within(dialog).getByText("Adopted")).toBeVisible();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(patch).not.toHaveBeenCalled();
  }
  await user.click(buttons[0]!);
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByRole("textbox", { name: "Note" })).toHaveValue(
    "Checked.",
  );
  await user.click(within(dialog).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(dialog).not.toBeInTheDocument());
  expect(buttons[0]?.parentElement).toHaveTextContent("Resolved");
});

it("shows local loading, catalogue failure, and empty history states", async () => {
  mount();
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.use(
    http.get(toolsPath, async () => {
      await gate;
      return error(500, "server_error", "Could not load tools.");
    }),
  );
  const user = userEvent.setup();
  const { container } = await renderWithProviders({
    path: root + "?help=tools",
  });
  expect(
    (await screen.findAllByRole("status", { name: "Loading…" })).length,
  ).toBeGreaterThan(0);
  release();
  expect(await screen.findByText("Could not load tools.")).toBeVisible();
  await accessible(container);
  await user.click(screen.getByRole("button", { name: "Run history" }));
  expect(
    await screen.findByRole("heading", { name: "No runs yet" }),
  ).toBeVisible();
  await accessible(container);
});

it("uses one interval policy for queued, running, hidden and terminal runs", () => {
  const now = Date.parse(instant);
  const run = { created_at: instant, status: "queued" };
  expect(runPollInterval(run, false, now)).toBe(1500);
  expect(
    runPollInterval({ ...run, status: "running" }, false, now + 30_001),
  ).toBe(4000);
  expect(runPollInterval(run, true, now)).toBe(false);
  for (const status of ["succeeded", "failed", "cancelled", "interrupted"]) {
    expect(runPollInterval({ ...run, status }, false, now)).toBe(false);
  }
});

it("rediscovers a running help request and cancels it on an explicit click", async () => {
  mount();
  const run = runDetail(project.id, {
    status: "running",
    step: "generate",
    items: [],
  });
  let cancelled = false;
  const cancel = vi.fn(() => {
    cancelled = true;
    return HttpResponse.json({ ...run, status: "cancelled", step: null });
  });
  server.use(
    http.get(runsPath, ({ request }) => {
      const status = new URL(request.url).searchParams.get("status");
      return HttpResponse.json(
        !cancelled && status === "running"
          ? [{ ...run, anchor_title: node.title }]
          : [],
      );
    }),
    http.get(runsPath + "/" + run.id, () =>
      HttpResponse.json({
        ...run,
        status: cancelled ? "cancelled" : "running",
      }),
    ),
    http.post(runsPath + "/" + run.id + "/cancel", cancel),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: root });
  await user.click(
    await screen.findByRole("link", { name: /free question.*running/i }),
  );
  await user.click(await screen.findByRole("button", { name: "Cancel run" }));
  expect(await screen.findByText("Cancelled", { exact: true })).toBeVisible();
  expect(cancel).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
});

it("sends a selected option to the idea pool and requires confirmation to erase a run", async () => {
  mount();
  const run = runDetail(project.id);
  const send = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({ text: "Save the watchman idea." });
    return HttpResponse.json({ id: "idea" }, { status: 201 });
  });
  const erase = vi.fn(() => new HttpResponse(null, { status: 204 }));
  const dismiss = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({ state: "dismissed" });
    const changed = { ...run.items[0]!, state: "dismissed" as const };
    run.items[0] = changed;
    return HttpResponse.json(changed);
  });
  server.use(
    http.get(runsPath + "/" + run.id, () => HttpResponse.json(run)),
    http.post(url("/api/projects/" + project.id + "/ideas"), send),
    http.patch(runsPath + "/" + run.id + "/items/:itemId", dismiss),
    http.get(runsPath, ({ request }) =>
      HttpResponse.json(
        new URL(request.url).searchParams.has("status")
          ? []
          : [{ ...run, anchor_title: null }],
      ),
    ),
    http.delete(runsPath + "/" + run.id, erase),
  );
  const user = userEvent.setup();
  await renderWithProviders({ path: root + "?run=" + run.id });
  await user.click(
    await screen.findByRole("button", { name: "Send to the idea pool" }),
  );
  let dialog = await screen.findByRole("dialog");
  const text = within(dialog).getByRole("textbox", { name: "Idea text" });
  await waitFor(() => expect(text).toBeEnabled());
  await user.clear(text);
  await user.type(text, "Save the watchman idea.");
  await user.click(
    within(dialog).getByRole("button", { name: "Send to the idea pool" }),
  );
  await waitFor(() => expect(dialog).not.toBeInTheDocument());
  expect(send).toHaveBeenCalledTimes(1);
  expect(dismiss).toHaveBeenCalledTimes(1);
  expect(
    screen.getByRole("link", { name: "Open idea in the pool" }),
  ).toHaveAttribute("href", root + "/ideas/idea");
  expect(
    screen.queryByRole("button", { name: "Send to the idea pool" }),
  ).toBeNull();
  await user.click(screen.getByRole("button", { name: "Run history" }));
  expect(
    await screen.findByText(
      "Known cost $0.004210003, plus 1 call with unknown cost",
    ),
  ).toBeVisible();
  await user.click(await screen.findByRole("button", { name: "Erase run" }));
  dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent("Older backups may still contain this run.");
  expect(erase).not.toHaveBeenCalled();
  await user.click(within(dialog).getByRole("button", { name: "Erase run" }));
  expect(
    await screen.findByRole("heading", { name: "Run history" }),
  ).toBeVisible();
  expect(erase).toHaveBeenCalledTimes(1);
});

const viewCases = [
  {
    tool: "enrich_cast",
    text: "She knows every tide by ear.",
    content: {
      ...option,
      kind: "character",
      scale: "recurring",
      name: "The night keeper",
      who: "She knows every tide by ear.",
      wants: "A quiet crossing",
      own_logic: "The pier comes first.",
      methods: "She listens before answering.",
      not_a_mask: "Her duties began years before the ferry arrived.",
      line: "She must decide who holds the bell.",
      enters_at: "At midnight",
      ties: [
        {
          name: "The watchman",
          how: "They share the same key.",
          written: false,
        },
      ],
      tie_targets: null,
      cards: [],
    } satisfies Schema["FigureContent"],
  },
  {
    tool: "arrange",
    text: "The fog clears by dawn.",
    content: {
      title: "Put the bell before the crossing",
      holds_because: "The crossing needs a signal.",
      costs: "The bell is heard across the harbour.",
      moves: [
        {
          gap: "later",
          title: "Leave room for dawn",
          purpose: "The fog clears by dawn.",
          parent_id: null,
          after_id: node.id,
        },
      ],
      leftover: [
        { node_id: node.id, reason: "This landing is already placed." },
      ],
      ideas: [],
    } satisfies Schema["Ordering"],
  },
  {
    tool: "import_outline",
    text: "A lamp stays lit after dawn.",
    content: {
      nodes: [
        {
          title: "The unlit pier",
          state: "rough",
          body: "A lamp stays lit after dawn.",
          purpose: null,
          pinned: false,
          children: [],
          entity_ids: [],
        },
      ],
    } satisfies Schema["ImportedOutlineContent"],
  },
] satisfies Array<{
  tool: Schema["ToolCode"];
  text: string;
  content: Record<string, unknown>;
}>;

it.each(viewCases)(
  "reads $tool results from its typed payload",
  async ({ tool, text, content }) => {
    mount();
    const run = runDetail(project.id, {
      tool,
      items: [item("sample-run", { content })],
    });
    server.use(http.get(runsPath + "/" + run.id, () => HttpResponse.json(run)));
    await renderWithProviders({ path: root + "?run=" + run.id });
    if (tool === "import_outline") {
      expect(await screen.findByDisplayValue(text)).toBeVisible();
      expect(screen.getByRole("button", { name: /^Adopt$/u })).toBeEnabled();
    } else if (tool === "arrange") {
      expect((await screen.findAllByText(text))[0]).toBeVisible();
      expect(screen.getByRole("button", { name: /^Adopt$/u })).toBeEnabled();
    } else {
      expect(await screen.findByText(text)).toBeVisible();
      expect(screen.queryByRole("button", { name: /^Adopt$/u })).toBeNull();
    }
  },
);

it("keeps an open idea dialog and its text when a cast result finishes loading", async () => {
  mount();
  const run = runDetail(project.id, {
    id: "loading-cast",
    tool: "enrich_cast",
    items: [
      item("loading-cast", {
        content: {
          ...viewCases[0]!.content,
          cards: [{ kind: "character", name: "The night keeper" }],
        },
      }),
    ],
  });
  let finish!: () => void;
  const loaded = new Promise<void>((resolve) => {
    finish = resolve;
  });
  server.use(
    http.get(runsPath + "/" + run.id, () => HttpResponse.json(run)),
    http.get(url("/api/projects/" + project.id + "/entities"), () =>
      HttpResponse.json<Schema["EntityOutput"][]>([]),
    ),
    http.get(
      url("/api/projects/" + project.id + "/assist/adoptions"),
      async () => {
        await loaded;
        return HttpResponse.json<Schema["AdoptionEntry"][]>([]);
      },
    ),
  );
  const user = userEvent.setup();
  try {
    await renderWithProviders({ path: root + "?run=" + run.id });
    await user.click(
      await screen.findByRole("button", { name: "Send to the idea pool" }),
    );
    const dialog = await screen.findByRole("dialog");
    const text = within(dialog).getByRole("textbox", { name: "Idea text" });
    await waitFor(() => expect(text).toBeEnabled());
    await user.clear(text);
    await user.type(text, "A bridge keeper");
    finish();
    await screen.findByText("Adopt", { exact: true });
    expect(screen.getByRole("dialog")).toBe(dialog);
    await user.type(text, " in the rain.");
    expect(text).toHaveValue("A bridge keeper in the rain.");
  } finally {
    finish();
  }
});
