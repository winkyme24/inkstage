// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, within } from "@testing-library/react";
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
import { instant, item, runDetail, tools } from "./support/assist";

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
  index.set(gap.id, { ...gap, position: null });
  expect(adoptionLanding(question, index, false)).toBeUndefined();
});

it("reports a place that cannot take an option and offers no adopt control", async () => {
  screenData([left], { ...bridge, tool: "free_question", anchor: {} });
  await renderWithProviders({ path: route + "?run=" + runId });
  expect(await screen.findByText(/no available place to write/u)).toBeVisible();
  expect(
    screen.queryByRole("button", { name: "Adopt", exact: true }),
  ).toBeNull();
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
  fireEvent.click(screen.getByRole("button", { name: "Adopt", exact: true }));
  const confirmation = within(
    await screen.findByRole("dialog", {
      name: "Write this option into the outline?",
    }),
  );
  fireEvent.click(
    confirmation.getByRole("button", { name: "Adopt", exact: true }),
  );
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
          nodes: [created],
          entity_ids: [],
          adoption: { id: entry.id, created_at: instant },
        } satisfies Schema["AdoptionOutput"],
        { status: 201 },
      );
    }),
    http.get(archive, () => HttpResponse.json(adopted ? [entry] : [])),
  );
  fireEvent.click(second.getByRole("button", { name: "Adopt", exact: true }));
  expect(await screen.findByText("Adopted into the outline.")).toBeVisible();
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
    gap: "restored_elsewhere",
    gap_parent: "present",
    gap_destination: {
      unplaced: false,
      parent_id: null,
      after_id: right.id,
      before_id: null,
    },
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
        nodes_created: [edited.id, created.id],
        cards_created: [],
        pieces_placed: [],
        anchor_id: left.id,
        gap_replaced: null,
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
  expect(screen.getByText(/different place/u)).toBeVisible();
  expect(screen.getByText(/After Last ferry/u)).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Open the later adoption" }),
  ).toBeVisible();
  expect(
    screen.getByText("The original node’s state stays as it is."),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Undo the rest" }));
  const confirm = within(
    await screen.findByRole("dialog", { name: "Undo the remaining changes?" }),
  );
  fireEvent.click(confirm.getByRole("button", { name: "Undo the rest" }));
  expect(await screen.findByText("Adoption undone")).toBeVisible();
  expect(undo).toHaveBeenCalledTimes(1);
});
