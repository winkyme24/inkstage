// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { focusManager, QueryClient } from "@tanstack/react-query";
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
import { createApi } from "../src/api/client";
import type { components } from "../src/api/schema";
import "../src/features/project-settings/project-settings.route";
import { settingsKeys } from "../src/features/project-settings/keys";
import {
  projectFields,
  ruleResource,
  settingsResource,
  writeProject,
} from "../src/features/project-settings/settings-data";
import { initializeI18n } from "../src/locales/i18n";
import { DraftStore, getDraftStore } from "../src/shared/draft-store";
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

type Settings = components["schemas"]["ProjectSettings"];
type Rule = components["schemas"]["ProjectRuleOutput"];
const path = `/p/${project.id}/settings`;
const projectUrl = url(`/api/projects/${project.id}`);
const settingsUrl = `${projectUrl}/settings`;
const rulesUrl = `${projectUrl}/rules`;
const original: Settings = {
  schema_version: 2,
  theme: "How a town adapts",
  genres: ["mystery"],
  tags: ["orchard"],
  target_forms: ["novel"],
  rigour: { logic: "medium", setting: "medium" },
};

useTestServer();

function mockSettings() {
  mockProject();
  server.use(
    http.get(settingsUrl, () => HttpResponse.json(original)),
    http.get(rulesUrl, () => HttpResponse.json([])),
  );
}

it("updates an open editor after a background save and keeps the source of its copied draft", async () => {
  mockSettings();
  let saved = original;
  server.use(
    http.get(settingsUrl, () => HttpResponse.json(saved)),
    http.put(settingsUrl, async ({ request }) => {
      saved = (await request.json()) as Settings;
      return HttpResponse.json(saved);
    }),
  );
  const other = new DraftStore("another-window", localStorage);
  const scope = {
    accountId: account.id,
    projectId: project.id,
    resource: settingsResource,
    resourceId: project.id,
  };
  const before = projectFields(project, original);
  const after = { ...before, theme: "The promise behind a garden" };
  const edits = { theme: { before: before.theme, value: after.theme } };
  const { draft } = other.write(scope, 0, project.name, edits);
  await renderWithProviders({ path });
  await userEvent.click(
    await screen.findByRole(
      "button",
      { name: "Open draft" },
      { timeout: 12_000 },
    ),
  );
  expect(screen.getByRole("textbox", { name: "Theme" })).toHaveValue(
    after.theme,
  );
  const api = createApi(await initializeI18n("en"), () => {});
  const store = await getDraftStore();
  const own = (await store.flush(account.id, api)).find(
    (draft) => draft.scope.resource === settingsResource,
  );
  expect(saved.theme).toBe(original.theme);
  if (!own) throw new Error("The manual draft was not retained");
  await act(async () => {
    await store.save(own, async () => {
      await writeProject(api, project.id, edits);
    });
  });
  await vi.waitFor(() => expect(saved.theme).toBe(after.theme));
  await vi.waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Save settings" }),
    ).toBeDisabled(),
  );
  expect(other.list(account.id, scope)).toEqual([draft]);
}, 30_000);

it("keeps the project settings frame available during loading and retries a failed read", async () => {
  mockSettings();
  let finish: () => void = () => {};
  const pending = new Promise<void>((resolve) => {
    finish = resolve;
  });
  server.use(
    http.get(settingsUrl, async () => {
      await pending;
      return error(500, "sample_failure", "The settings could not be loaded.");
    }),
  );
  await renderWithProviders({ path });
  expect(
    await screen.findByRole("heading", { name: "Project settings" }),
  ).toBeVisible();
  expect(
    within(screen.getByRole("main")).getAllByText(/Loading/u).length,
  ).toBeGreaterThan(0);
  finish();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "The settings could not be loaded.",
  );
  mockSettings();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(
    await screen.findByRole("textbox", { name: "Project name" }),
  ).toHaveValue(project.name);
});

it("loads the project and saves identity and the complete settings document", async () => {
  mockSettings();
  let identity = project;
  let settings = original;
  const write = vi.fn();
  server.use(
    http.get(projectUrl, () => HttpResponse.json(identity)),
    http.patch(projectUrl, async ({ request }) => {
      const data = (await request.json()) as Partial<typeof project>;
      identity = { ...identity, ...data };
      return HttpResponse.json(identity);
    }),
    http.get(settingsUrl, () => HttpResponse.json(settings)),
    http.put(settingsUrl, async ({ request }) => {
      settings = (await request.json()) as Settings;
      write(settings);
      return HttpResponse.json(settings);
    }),
  );
  await renderWithProviders({ path });
  const name = await screen.findByRole("textbox", { name: "Project name" });
  expect(name).toHaveValue(project.name);
  expect(await screen.findByText("No author’s rules yet")).toBeVisible();
  fireEvent.change(name, { target: { value: "Orchard at dawn" } });
  const theme = screen.getByRole("textbox", { name: "Theme" });
  fireEvent.compositionStart(theme);
  fireEvent.change(theme, {
    target: { value: "Who gets to tell a town’s history" },
  });
  fireEvent.submit(theme.closest("form")!);
  expect(write).not.toHaveBeenCalled();
  fireEvent.compositionEnd(theme);
  await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
  await vi.waitFor(() => expect(identity.name).toBe("Orchard at dawn"));
  await vi.waitFor(() =>
    expect(write).toHaveBeenCalledWith({
      ...original,
      genre_other: null,
      theme: "Who gets to tell a town’s history",
    }),
  );
  expect(
    await within(screen.getByRole("banner")).findByText("Orchard at dawn"),
  ).toBeVisible();
  await accessible();
}, 30_000);

it("keeps a confirmed settings save while an older refresh finishes and the next one fails", async () => {
  mockSettings();
  let release!: () => void;
  let started!: () => void;
  let returned!: () => void;
  const late = new Promise<void>((resolve) => {
    release = resolve;
  });
  const start = new Promise<void>((resolve) => {
    started = resolve;
  });
  const end = new Promise<void>((resolve) => {
    returned = resolve;
  });
  let nextRead: "initial" | "hold" | "write" | "offline" = "initial";
  const load = vi.fn(async () => {
    if (nextRead === "hold") {
      nextRead = "write";
      started();
      await late;
      returned();
    } else if (nextRead === "offline") {
      return error(503, "unexpected", "Temporarily offline");
    }
    return HttpResponse.json(original);
  });
  server.use(
    http.get(settingsUrl, load),
    http.put(settingsUrl, async ({ request }) => {
      nextRead = "offline";
      return HttpResponse.json(await request.json());
    }),
  );
  await renderWithProviders({ path });
  const theme = await screen.findByRole("textbox", { name: "Theme" });
  try {
    nextRead = "hold";
    focusManager.setFocused(false);
    focusManager.setFocused(true);
    await start;
    fireEvent.change(theme, { target: { value: "Confirmed theme" } });
    await userEvent.click(
      screen.getByRole("button", { name: "Save settings" }),
    );
    await screen.findByText("Saved");
    await act(async () => {
      release();
      await end;
    });
    await waitFor(() => expect(load).toHaveBeenCalledTimes(4));
    expect(theme).toHaveValue("Confirmed theme");
    expect(screen.queryByText("Temporarily offline")).toBeNull();
  } finally {
    release();
    focusManager.setFocused(undefined);
  }
});

it("retains a rejected settings edit and compares the current value before overwriting", async () => {
  mockSettings();
  let settings = original;
  const write = vi.fn();
  server.use(
    http.get(settingsUrl, () => HttpResponse.json(settings)),
    http.put(settingsUrl, async ({ request }) => {
      const incoming = (await request.json()) as Settings;
      write(incoming);
      if (write.mock.calls.length === 1)
        return error(422, "validation_failed", "This change was rejected.");
      settings = incoming;
      return HttpResponse.json(settings);
    }),
  );
  const view = await renderWithProviders({ path });
  const theme = await screen.findByRole("textbox", { name: "Theme" });
  fireEvent.change(theme, { target: { value: "An inherited promise" } });
  await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "This change was rejected.",
  );
  settings = { ...original, theme: "A town forgets its old promise" };
  view.unmount();
  await renderWithProviders({ path });
  expect(await screen.findByRole("textbox", { name: "Theme" })).toHaveValue(
    "An inherited promise",
  );
  await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
  const dialog = await screen.findByRole("dialog");
  expect(
    within(dialog).getByText("A town forgets its old promise"),
  ).toBeVisible();
  expect(write).toHaveBeenCalledOnce();
  await userEvent.click(
    within(dialog).getByRole("button", { name: "Keep my draft" }),
  );
  await vi.waitFor(() => expect(write).toHaveBeenCalledTimes(2));
}, 30_000);

it("offers explicit retry and copy for uncertain rule creation", async () => {
  mockSettings();
  const post = vi
    .fn()
    .mockImplementationOnce(() => HttpResponse.error())
    .mockImplementation(() =>
      HttpResponse.json(
        {
          id: "00000000-0000-4000-8000-000000000011",
          project_id: project.id,
          text: "Track the location of the brass key.",
          applies_to: null,
          created_at: project.created_at,
          updated_at: project.updated_at,
        },
        { status: 201 },
      ),
    );
  server.use(http.post(rulesUrl, post));
  await renderWithProviders({ path });
  await userEvent.click(await screen.findByRole("link", { name: "Add rule" }));
  const dialog = within(await screen.findByRole("dialog"));
  const input = dialog.getByRole("textbox", { name: "Rule" });
  fireEvent.change(input, {
    target: { value: "Track the location of the brass key." },
  });
  await userEvent.click(dialog.getByRole("button", { name: "Save rule" }));
  expect(
    await dialog.findByRole("link", { name: "Check rules in a new tab" }),
  ).toBeVisible();
  expect(dialog.getByRole("button", { name: "Copy rule text" })).toBeEnabled();
  fireEvent.keyDown(input, { key: "s", ctrlKey: true });
  expect(post).toHaveBeenCalledOnce();
  await userEvent.click(
    dialog.getByRole("button", { name: "I checked. Add the rule" }),
  );
  await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(2));
});

it("creates and edits a scoped rule, keeps the server order, and deletes and restores it", async () => {
  const mount = vi.spyOn(QueryClient.prototype, "mount");
  mockSettings();
  const sample = {
    project_id: project.id,
    applies_to: null,
    created_at: project.created_at,
    updated_at: project.updated_at,
  };
  const first: Rule = {
    ...sample,
    id: "00000000-0000-4000-8000-000000000010",
    text: "Track the location of the brass key.",
  };
  const nextId = "00000000-0000-4000-8000-000000000011";
  let added: Rule | undefined;
  let deleted = false;
  let restored = false;
  let releaseDetail!: () => void;
  const detail = new Promise<void>((resolve) => {
    releaseDetail = resolve;
  });
  const patch = vi.fn();
  server.use(
    http.get(rulesUrl, async ({ request }) => {
      const search = new URL(request.url).searchParams;
      const trash = search.get("deleted") === "true";
      if (restored && search.get("limit") === "100") await detail;
      return HttpResponse.json(
        trash
          ? deleted && added
            ? [{ ...added, deleted_at: project.updated_at }]
            : []
          : added && !deleted
            ? [added, first]
            : [first],
      );
    }),
    http.post(rulesUrl, async ({ request }) => {
      const body = (await request.json()) as Pick<Rule, "text" | "applies_to">;
      added = { ...sample, id: nextId, ...body };
      return HttpResponse.json(added, { status: 201 });
    }),
    http.patch(`${rulesUrl}/${nextId}`, async ({ request }) => {
      const body = (await request.json()) as Pick<Rule, "text" | "applies_to">;
      patch(body);
      added = { ...added!, ...body };
      return HttpResponse.json(added);
    }),
    http.delete(`${rulesUrl}/${nextId}`, () => {
      deleted = true;
      return new HttpResponse(null, { status: 204 });
    }),
    http.post(`${rulesUrl}/${nextId}/restore`, () => {
      deleted = false;
      restored = true;
      return HttpResponse.json(added);
    }),
  );
  await renderWithProviders({ path });
  const cache = mount.mock.contexts[0] as QueryClient;
  mount.mockRestore();
  await screen.findByRole("textbox", { name: "Project name" });
  await userEvent.click(await screen.findByRole("link", { name: "Add rule" }));
  let dialog = within(await screen.findByRole("dialog"));
  fireEvent.change(dialog.getByRole("textbox", { name: "Rule" }), {
    target: { value: "This rule was only a trial." },
  });
  await userEvent.click(dialog.getByRole("button", { name: "Cancel" }));
  const confirm = within(
    await screen.findByRole("dialog", { name: "Discard these changes?" }),
  );
  await userEvent.click(
    confirm.getByRole("button", { name: "Discard changes" }),
  );
  expect(added).toBeUndefined();
  await userEvent.click(await screen.findByRole("link", { name: "Add rule" }));
  dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByRole("textbox", { name: "Rule" })).toHaveValue("");
  fireEvent.change(dialog.getByRole("textbox", { name: "Rule" }), {
    target: { value: "The bridge closes during a flood." },
  });
  await userEvent.selectOptions(
    dialog.getByRole("combobox", { name: "Applies to" }),
    "setting",
  );
  await userEvent.click(dialog.getByRole("button", { name: "Save rule" }));
  const created = await screen.findByText("The bridge closes during a flood.");
  const collection = created.closest("ul")!;
  expect(
    within(collection)
      .getAllByRole("listitem")
      .map((row) => row.querySelector("p")?.textContent),
  ).toEqual([created.textContent, first.text]);
  await userEvent.click(
    within(created.closest("li")!).getByRole("link", { name: "Edit" }),
  );
  dialog = within(await screen.findByRole("dialog"));
  const text = await dialog.findByRole("textbox", { name: "Rule" });
  fireEvent.change(text, {
    target: { value: "The bridge closes when the river covers its marker." },
  });
  await userEvent.click(dialog.getByRole("button", { name: "Save rule" }));
  const updated = await screen.findByText(
    "The bridge closes when the river covers its marker.",
  );
  expect(patch).toHaveBeenCalledWith({
    text: updated.textContent,
  });
  await userEvent.click(
    within(updated.closest("li")!).getByRole("button", { name: "Delete" }),
  );
  dialog = within(await screen.findByRole("dialog"));
  await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
  await vi.waitFor(() => expect(updated).not.toBeInTheDocument());
  await vi.waitFor(() =>
    expect(
      within(screen.getByText(first.text).closest("li")!).getByRole("link", {
        name: "Edit",
      }),
    ).toHaveFocus(),
  );
  cache.setQueryData(settingsKeys.detail(project.id, nextId), null);
  (await getDraftStore()).write(
    {
      accountId: account.id,
      projectId: project.id,
      resource: ruleResource,
      resourceId: nextId,
    },
    0,
    project.name,
    { text: { before: updated.textContent, value: "An unsaved rule edit." } },
    false,
    undefined,
    true,
  );
  await userEvent.click(screen.getByRole("link", { name: "Recently deleted" }));
  await userEvent.click(await screen.findByRole("button", { name: "Restore" }));
  expect(await screen.findByText("No recently deleted rules")).toBeVisible();
  expect(
    screen.getByRole("heading", { name: /^Recently deleted$/u }),
  ).toHaveFocus();
  await userEvent.click(screen.getByRole("link", { name: "Back to rules" }));
  try {
    const restoredRow = await screen.findByText(
      "The bridge closes when the river covers its marker.",
    );
    await userEvent.click(
      within(restoredRow.closest("li")!).getByRole("link", { name: "Edit" }),
    );
    dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByRole("textbox", { name: "Rule" })).toHaveValue(
      "An unsaved rule edit.",
    );
    expect(dialog.getByRole("button", { name: "Save rule" })).toBeEnabled();
  } finally {
    releaseDetail();
  }
}, 45_000);

it("sign-out lists project settings still waiting for the author's save", async () => {
  mockSettings();
  const write = vi.fn();
  server.use(
    http.put(settingsUrl, () => {
      write();
      return HttpResponse.json(original);
    }),
    http.delete(
      url("/api/local/session"),
      () => new HttpResponse(null, { status: 204 }),
    ),
  );
  await renderWithProviders({ path });
  const theme = await screen.findByRole("textbox", { name: "Theme" });
  fireEvent.change(theme, { target: { value: "A garden in winter" } });
  await userEvent.click(screen.getByRole("button", { name: "Close session" }));
  const dialog = within(
    await screen.findByRole("dialog", {
      name: "Some drafts are still unsaved",
    }),
  );
  expect(dialog.getByText(project.name)).toBeVisible();
  await userEvent.click(
    dialog.getByRole("button", { name: "Keep drafts and close session" }),
  );
  await screen.findByRole("heading", {
    name: "Open Inkstage from its shortcut",
  });
  expect(write).not.toHaveBeenCalled();
});

it("commits a genre only after Add and explains each invalid field", async () => {
  mockSettings();
  await renderWithProviders({ path });
  const genre = await screen.findByRole("combobox", { name: "Genres" });
  fireEvent.change(genre, { target: { value: "other" } });
  const save = screen.getByRole("button", { name: "Save settings" });
  expect(save).toBeDisabled();
  expect(
    screen.queryByRole("textbox", { name: "Other genre" }),
  ).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Add genre" }));
  expect(screen.getByRole("textbox", { name: "Other genre" })).toBeInvalid();
  const name = screen.getByRole("textbox", { name: "Project name" });
  const theme = screen.getByRole("textbox", { name: "Theme" });
  const tags = screen.getByRole("textbox", { name: "Tags" });
  for (const [field, value] of [
    [name, ""],
    [theme, "x".repeat(4001)],
    [tags, "x".repeat(51)],
  ] as const) {
    fireEvent.change(field, { target: { value } });
    expect(field).toBeInvalid();
    expect(field).toHaveAccessibleDescription();
  }
  expect(save).toBeDisabled();
});

it("preserves a different field saved elsewhere and typing while a write is pending", async () => {
  mockSettings();
  let settings = original;
  let finish!: () => void;
  const wait = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const write = vi.fn();
  server.use(
    http.get(settingsUrl, () => HttpResponse.json(settings)),
    http.put(settingsUrl, async ({ request }) => {
      const next = (await request.json()) as Settings;
      write(next);
      await wait;
      settings = next;
      return HttpResponse.json(next);
    }),
  );
  await renderWithProviders({ path });
  const theme = await screen.findByRole("textbox", { name: "Theme" });
  fireEvent.change(theme, { target: { value: "An unfamiliar trail" } });
  settings = { ...settings, tags: ["changed elsewhere"] };
  const save = screen.getByRole("button", { name: "Save settings" });
  await userEvent.click(save);
  await vi.waitFor(() => expect(write).toHaveBeenCalledOnce());
  expect(write).toHaveBeenLastCalledWith(
    expect.objectContaining({ tags: ["changed elsewhere"] }),
  );
  expect(theme).not.toBeDisabled();
  fireEvent.change(theme, {
    target: { value: "A trail that appears at dawn" },
  });
  finish();
  await vi.waitFor(() => expect(save).toBeEnabled());
  expect(theme).toHaveValue("A trail that appears at dawn");
  await userEvent.click(save);
  await vi.waitFor(() => expect(write).toHaveBeenCalledTimes(2));
  expect(write).toHaveBeenLastCalledWith(
    expect.objectContaining({
      theme: "A trail that appears at dawn",
      tags: ["changed elsewhere"],
    }),
  );
}, 30_000);

it("requires explicit confirmation before retrying a new rule with an unknown outcome", async () => {
  mockSettings();
  const post = vi.fn();
  server.use(
    http.post(rulesUrl, async ({ request }) => {
      const body = (await request.json()) as Pick<Rule, "text" | "applies_to">;
      post(body);
      if (post.mock.calls.length === 1) return HttpResponse.error();
      return HttpResponse.json(
        {
          ...body,
          id: "5f35e9dd-13a4-4c71-ab47-f6229682f124",
          project_id: project.id,
          created_at: "2026-01-01T00:00:00Z",
        } satisfies Rule,
        { status: 201 },
      );
    }),
  );
  await renderWithProviders({ path });
  await userEvent.click(await screen.findByRole("link", { name: "Add rule" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.type(
    dialog.getByRole("textbox", { name: "Rule" }),
    "Keep a map by the door.",
  );
  await userEvent.click(dialog.getByRole("button", { name: "Save rule" }));
  const retry = await dialog.findByRole("button", {
    name: "I checked. Add the rule",
  });
  expect(post).toHaveBeenCalledOnce();
  expect(dialog.getByRole("textbox", { name: "Rule" })).toHaveValue(
    "Keep a map by the door.",
  );
  await userEvent.click(retry);
  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
  expect(post).toHaveBeenCalledTimes(2);
}, 30_000);

it("moves typing during a new rule save to the created rule without another POST", async () => {
  mockSettings();
  let finish!: () => void;
  const wait = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const post = vi.fn();
  const patch = vi.fn();
  let rule: Rule | undefined;
  server.use(
    http.get(rulesUrl, () => HttpResponse.json(rule ? [rule] : [])),
    http.post(rulesUrl, async ({ request }) => {
      const body = (await request.json()) as Pick<Rule, "text" | "applies_to">;
      post(body);
      await wait;
      rule = {
        id: "5f35e9dd-13a4-4c71-ab47-f6229682f124",
        project_id: project.id,
        ...body,
        created_at: "2026-01-01T00:00:00Z",
      };
      return HttpResponse.json(rule, { status: 201 });
    }),
    http.patch(rulesUrl + "/:ruleId", async ({ request }) => {
      const body = (await request.json()) as Partial<Rule>;
      patch(body);
      rule = { ...rule!, ...body };
      return HttpResponse.json(rule);
    }),
  );
  await renderWithProviders({ path });
  await userEvent.click(await screen.findByRole("link", { name: "Add rule" }));
  const input = await screen.findByRole("textbox", { name: "Rule" });
  expect(input).toHaveFocus();
  fireEvent.change(input, {
    target: { value: "Leave a lantern by the bridge." },
  });
  await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
  await vi.waitFor(() => expect(post).toHaveBeenCalledOnce());
  fireEvent.change(input, {
    target: { value: "Leave two lanterns by the bridge." },
  });
  finish();
  await waitFor(
    () => {
      expect(input).not.toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Save rule" })).toBeEnabled();
    },
    { timeout: 12_000 },
  );
  expect(screen.getByRole("textbox", { name: "Rule" })).toHaveValue(
    "Leave two lanterns by the bridge.",
  );
  await userEvent.click(screen.getByRole("button", { name: "Save rule" }));
  await waitFor(
    () =>
      expect(patch).toHaveBeenCalledWith({
        text: "Leave two lanterns by the bridge.",
      }),
    { timeout: 12_000 },
  );
  expect(post).toHaveBeenCalledOnce();
}, 45_000);
