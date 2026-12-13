// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient } from "@tanstack/react-query";
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/ideas/ideas.route";
import { registerShellRoute } from "../src/shell/routes";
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
  expect(within(screen.getByRole("main")).getByText(/Loading/u)).toBeVisible();
  finish();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The ideas could not be loaded.",
  );
  list([]);
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("No matching ideas")).toBeVisible();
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
  fireEvent.change(screen.getByLabelText("Status"), {
    target: { value: "discarded" },
  });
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
    "The idea could not be saved.",
  );
  expect(input).toHaveValue(draft);
  expect(save).toHaveBeenCalledOnce();
  expect(save).toHaveBeenCalledWith({ text: draft });
  await accessible();
  await userEvent.keyboard("{Escape}");
  expect(trigger).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(await screen.findByRole("textbox", { name: "New idea" })).toHaveValue(
    draft,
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
    tags: ["roof"],
  });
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
  await renderWithProviders({ path });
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
    screen.getByRole("button", { name: "Finish updating the idea" }),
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
  await screen.findByText("No matching ideas");
  await userEvent.selectOptions(screen.getByLabelText("Status"), "discarded");
  await userEvent.click(
    await screen.findByRole("button", { name: "Bring back" }),
  );
  await screen.findByText("No matching ideas");
  await userEvent.selectOptions(screen.getByLabelText("Status"), "loose");
  await userEvent.click(
    await screen.findByRole("button", { name: "Delete idea" }),
  );
  const confirm = await screen.findByRole("dialog");
  await userEvent.click(
    within(confirm).getByRole("button", { name: "Delete idea" }),
  );
  await screen.findByText("No matching ideas");
  await userEvent.click(screen.getByRole("link", { name: "Recently deleted" }));
  await userEvent.click(
    await screen.findByRole("button", { name: "Restore idea" }),
  );
  expect(await screen.findByText("No recently deleted ideas")).toBeVisible();
  await userEvent.click(screen.getByRole("link", { name: "Ideas" }));
  expect(await screen.findByText(idea.text)).toBeVisible();
});
