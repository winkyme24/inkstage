// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import { adoptionLanding } from "../src/features/assist/adoption-data";
import "../src/features/outline/outline.route";
import {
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
const route = "/p/" + project.id;
const api = url("/api/projects/" + project.id);
const archive = api + "/assist/adoptions";
const runId = "adoption-run";
const runEndpoint = api + "/assist/runs/" + runId;
const write = runEndpoint + "/items/" + runId + "-item/adopt";

function node(
  id: string,
  position: number | null,
  properties: Partial<Schema["TreeNode"]> = {},
): Schema["TreeNode"] {
  return {
    id,
    title: id,
    position,
    children: [],
    origin_item_id: null,
    created_at: instant,
    updated_at: instant,
    parent_id: null,
    pinned: false,
    revision: 1,
    state: "rough",
    ...properties,
  };
}

const left = node("Lantern quay", 1);
const gap = node("An unanswered knock", 2, { state: "open" });
const right = node("Last ferry", 3);
const edited = node("The bell stays", 4);
const created = node("The quiet crossing", 5);
const entry: Schema["AdoptionEntry"] = {
  id: "adoption-one",
  item_id: runId + "-item",
  run_id: runId,
  tool: "bridge",
  created_at: instant,
  undone_at: null,
  nodes_created: 2,
  cards_created: 0,
  pieces_placed: 0,
  anchor_fixed: 0,
  gap_replaced: 1,
};
const bridge = runDetail(project.id, {
  id: runId,
  tool: "bridge",
  anchor: { after_id: left.id, before_id: right.id },
});
const adoptButton = /^Adopt$/u;

async function submitAdoption(dialog: ReturnType<typeof within>) {
  const button = dialog.getByRole("button", { name: adoptButton });
  await waitFor(() =>
    expect(button).not.toHaveAttribute("aria-disabled", "true"),
  );
  await userEvent.click(button);
}

function screenData(tree = [left, gap, right], run = bridge) {
  mockProject();
  server.use(
    http.get(url("/api/assist/tools"), () => HttpResponse.json(tools)),
    http.get(api + "/outline/nodes", () =>
      HttpResponse.json({ tree, unplaced: [] }),
    ),
    http.get(api + "/outline/nodes/:id", ({ params }) =>
      HttpResponse.json(tree.find(({ id }) => id === params.id) ?? left),
    ),
    http.get(api + "/assist/runs", () => HttpResponse.json([])),
    http.get(runEndpoint, () => HttpResponse.json(run)),
    http.get(archive, () => HttpResponse.json([])),
  );
}

useTestServer();

it("reads the actual siblings and the server rule for a single replaceable gap", () => {
  const index = new Map([left, gap, right].map((node) => [node.id, node]));
  expect(adoptionLanding(bridge, index, false)).toEqual({ gap });
  const linked = { ...gap, scene_ids: ["linked-scene"] };
  index.set(gap.id, linked);
  expect(adoptionLanding(bridge, index, false)).toEqual({
    parent: undefined,
    after: left,
    before: linked,
  });
  const pinned = { ...gap, pinned: true };
  index.set(gap.id, pinned);
  expect(adoptionLanding(bridge, index, false)).toEqual({
    parent: undefined,
    after: left,
    before: pinned,
  });
  const settle = runDetail(project.id, {
    tool: "justify",
    anchor: { node_id: gap.id },
  });
  index.set(gap.id, gap);
  expect(adoptionLanding(settle, index, false)).toEqual({
    parent: gap,
    after: undefined,
  });
  const question = { ...settle, tool: "free_question" as const };
  expect(adoptionLanding(question, index, false)).toEqual({ gap });
  expect(adoptionLanding(question, index, true)).toEqual({
    parent: gap,
    after: undefined,
  });
  index.set(gap.id, { ...linked, parent_id: left.id });
  expect(adoptionLanding(question, index, false)).toEqual({
    parent: left,
    before: { ...linked, parent_id: left.id },
  });
  index.set(gap.id, { ...gap, position: null });
  expect(adoptionLanding(question, index, false)).toBeUndefined();
});

it("reports a place that cannot take an option and offers no adopt control", async () => {
  screenData([left], { ...bridge, tool: "free_question", anchor: {} });
  await renderWithProviders({ path: route + "?run=" + runId });
  expect(await screen.findByText(/no available place to write/u)).toBeVisible();
  expect(screen.queryByRole("button", { name: /^Adopt$/u })).toBeNull();
});

it("preserves an edited option and asks before accepting changed surroundings", async () => {
  screenData();
  const posted = vi.fn();
  let adopted = false;
  server.use(
    http.post(write, async ({ request }) => {
      const body = (await request.json()) as Schema["Adoption"];
      posted(body);
      return error(409, "assist.outline_changed", "The outline has changed.", {
        changed: [left.id],
      });
    }),
  );
  await renderWithProviders({ path: route + "?run=" + runId });
  expect(await screen.findByText(/Replace the open gap/u)).toBeVisible();
  const text = screen.getByRole("textbox", { name: /Text for/u });
  fireEvent.change(text, { target: { value: "Keep the signal quiet." } });
  fireEvent.click(screen.getByRole("button", { name: /^Adopt$/u }));
  const confirmation = within(
    await screen.findByRole("dialog", {
      name: "Write this option into the outline?",
    }),
  );
  await submitAdoption(confirmation);
  const second = within(
    await screen.findByRole("dialog", { name: "Adopt anyway?" }),
  );
  expect(second.getByText(left.title)).toBeVisible();
  expect(posted).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      accept_changes: false,
      nodes: [expect.objectContaining({ body: "Keep the signal quiet." })],
    }),
  );
  server.use(
    http.post(write, async ({ request }) => {
      posted(await request.json());
      adopted = true;
      return HttpResponse.json(
        {
          item: item(runId, { state: "picked" }),
          nodes: [{ ...created, body: "Keep the signal quiet." }],
          entity_ids: [],
          adoption: { id: entry.id, created_at: instant },
        } satisfies Schema["AdoptionOutput"],
        { status: 201 },
      );
    }),
    http.get(archive, () => HttpResponse.json(adopted ? [entry] : [])),
  );
  await submitAdoption(second);
  expect(await screen.findByText("Adopted into the outline.")).toBeVisible();
  expect(screen.getByText("Keep the signal quiet.")).toBeVisible();
  expect(screen.queryByText(option.nodes[0]!.body!)).toBeNull();
  expect(posted).toHaveBeenLastCalledWith(
    expect.objectContaining({
      accept_changes: true,
      nodes: [expect.objectContaining({ body: "Keep the signal quiet." })],
    }),
  );
});

it("loads undo detail on demand and uses the preview when an edited node must stay", async () => {
  screenData([left, right, edited, created]);
  const preview: Schema["UndoPreview"] = {
    anchor: "kept",
    gap: "kept",
    gap_parent: "present",
    gap_destination: null,
    complete: false,
    effects: [
      { id: edited.id, kind: "node", status: "changed", reason: "edited" },
      { id: created.id, kind: "node", status: "untouched" },
      {
        id: "later-node",
        kind: "node",
        status: "changed",
        reason: "replaced",
        replacing_adoption_id: "later-adoption",
      },
      { id: left.id, kind: "anchor", status: "untouched" },
    ],
  };
  const details = vi.fn(() =>
    HttpResponse.json({
      ...entry,
      preview,
      report: null,
      effects: {
        names: { [gap.id]: gap.title, [created.id]: created.title },
        nodes_created: [edited.id, created.id],
        cards_created: [],
        pieces_placed: [],
        anchor_id: left.id,
        gap_replaced: {
          node_id: gap.id,
          parent_id: null,
          parent_status: "root",
          previous_sibling_id: null,
          previous_sibling_status: null,
          next_sibling_id: null,
          next_sibling_status: null,
        },
      },
    } satisfies Schema["AdoptionDetail"]),
  );
  const undo = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({ keep_edited: true });
    return HttpResponse.json({
      ...preview,
      kept: [{ id: edited.id, kind: "node", reason: "edited" }],
      removed_node_ids: [created.id],
      removed_entity_ids: [],
      unplaced_node_ids: [],
    });
  });
  server.use(
    http.get(archive, () => HttpResponse.json([entry])),
    http.get(archive + "/" + entry.id, details),
    http.post(archive + "/" + entry.id + "/undo", undo),
  );
  await renderWithProviders({ path: route + "?help=adoptions" });
  const record = await screen.findByRole("button", { name: /Added 2 nodes/u });
  expect(details).not.toHaveBeenCalled();
  fireEvent.click(record);
  expect(await screen.findByText("Edited since adoption.")).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Open the later adoption" }),
  ).toHaveTextContent("Open the later adoption");
  expect(
    screen.getByText("The original node’s state stays as it is."),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Undo anyway" }));
  const confirm = within(
    await screen.findByRole("dialog", { name: "Undo this adoption?" }),
  );
  expect(confirm.getByText(/original gap will not come back/u)).toBeVisible();
  const undoButton = confirm.getByRole("button", { name: "Undo anyway" });
  await waitFor(() =>
    expect(undoButton).not.toHaveAttribute("aria-disabled", "true"),
  );
  await userEvent.click(undoButton);
  expect(await screen.findByText("Adoption undone")).toBeVisible();
  expect(
    screen.getByText(/An unanswered knock.+did not return/u),
  ).toBeVisible();
  expect(screen.queryByText(/undo the later adoption first/i)).toBeNull();
  expect(undo).toHaveBeenCalledTimes(1);
});

it.each(["failed", "cancelled"] as const)(
  "repeats the pasted outline from a %s run",
  async (status) => {
    const text = "First line.\n\nSecond line.";
    screenData([], {
      ...bridge,
      tool: "import_outline",
      status,
      anchor: {},
      items: [],
      input: { text },
    });
    await renderWithProviders({ path: route + "?run=" + runId });
    await userEvent.click(
      await screen.findByRole("button", { name: "Set up another run" }),
    );
    await waitFor(async () =>
      expect(
        await screen.findByRole("textbox", { name: "Paste an outline" }),
      ).toHaveValue(text),
    );
  },
);

it("keeps draft nodes reachable after the anchor disappears and includes them in the idea", async () => {
  screenData();
  const page = await renderWithProviders({ path: route + "?run=" + runId });
  fireEvent.change(await screen.findByRole("textbox", { name: /Text for/u }), {
    target: { value: "My revised crossing." },
  });
  page.unmount();
  screenData([gap, right]);
  await renderWithProviders({ path: route + "?run=" + runId });
  expect(await screen.findByRole("textbox", { name: /Text for/u })).toHaveValue(
    "My revised crossing.",
  );
  expect(screen.getByRole("button", { name: adoptButton })).toBeDisabled();
  await userEvent.click(
    screen.getByRole("button", { name: "Send to the idea pool" }),
  );
  const text = await within(await screen.findByRole("dialog")).findByRole(
    "textbox",
    { name: "Idea text" },
  );
  expect(text).toHaveValue("# The evening bell\n\nMy revised crossing.");
});

it("shows this window's draft after another window adopts different words", async () => {
  const other = {
    ...created,
    body: "Another window wrote this.",
    origin_item_id: entry.item_id,
  };
  let adopted = false;
  screenData();
  server.use(
    http.get(api + "/outline/nodes", () =>
      HttpResponse.json({
        tree: adopted ? [left, other, right] : [left, gap, right],
        unplaced: [],
      }),
    ),
    http.get(archive, () => HttpResponse.json(adopted ? [entry] : [])),
    http.post(write, () => {
      adopted = true;
      return error(409, "assist.already_adopted", "Already adopted", {
        adoption_id: entry.id,
      });
    }),
  );
  await renderWithProviders({ path: route + "?run=" + runId });
  fireEvent.change(await screen.findByRole("textbox", { name: /Text for/u }), {
    target: { value: "This window's words." },
  });
  await userEvent.click(screen.getByRole("button", { name: adoptButton }));
  await submitAdoption(within(await screen.findByRole("dialog")));
  expect(
    await screen.findByText(/the text in the outline differs from this draft/i),
  ).toBeVisible();
  expect(screen.getByText("This window's words.")).toBeVisible();
  await userEvent.click(
    screen.getByRole("button", { name: "Send to the idea pool" }),
  );
  expect(await screen.findByRole("textbox", { name: "Idea text" })).toHaveValue(
    "# The evening bell\n\nThis window's words.",
  );
});

it("shows editable titles, an open state, and an empty body hint on every proposed node", async () => {
  screenData([left, gap, right], {
    ...bridge,
    items: [
      item(runId, {
        content: {
          ...option,
          nodes: [{ ...option.nodes[0]!, body: null, state: "open" }],
        },
      }),
    ],
  });
  await renderWithProviders({ path: route + "?run=" + runId });
  const title = await screen.findByDisplayValue("The evening bell");
  expect(title).toBeEnabled();
  const state = screen.getByRole("combobox", { name: "State" });
  expect(state).toHaveValue("open");
  const body = screen.getByPlaceholderText("Title only, no body");
  await userEvent.type(body, "The bell hangs inside the door.");
  expect(body).toHaveValue("The bell hangs inside the door.");
});

it("names the original node's state change in the adoption confirmation", async () => {
  screenData([gap], {
    ...bridge,
    tool: "free_question",
    anchor: { node_id: gap.id },
  });
  await renderWithProviders({ path: route + "?run=" + runId });
  await userEvent.click(
    await screen.findByRole("checkbox", {
      name: "Mark the original node as settled",
    }),
  );
  await userEvent.click(screen.getByRole("button", { name: adoptButton }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(
    await dialog.findByText(
      "The original node will also be marked as settled.",
    ),
  ).toBeVisible();
});
