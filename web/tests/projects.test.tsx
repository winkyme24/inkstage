// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import type { DefaultBodyType, PathParams } from "msw";
import { File as NodeFile } from "node:buffer";
import { useNavigate } from "react-router";
import { expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import { lastOpenedProject, rememberProject } from "../src/shell/last-project";
import { registerShellRoute } from "../src/shell/routes";
import "../src/features/projects/projects.route";
import {
  accessible,
  account,
  error,
  mockSignedIn,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

type Project = components["schemas"]["ProjectOutput"];
type ListedProject = Project | components["schemas"]["DeletedProjectOutput"];
type ImportResult = components["schemas"]["ImportResult"];
const endpoint = url("/api/projects");

function projectFile(contents = "{}") {
  // MSW's Request reads Node Blob data, whereas jsdom's File is a DOM wrapper.
  return new NodeFile([contents], "example.json", {
    type: "application/json",
  }) as unknown as File;
}

registerShellRoute({
  path: "/p/:project",
  Component: () => <h1>Test outline</h1>,
});

useTestServer();

async function projectPage(handler: Parameters<typeof http.get>[1]) {
  mockSignedIn();
  server.use(http.get(endpoint, handler));
  return renderWithProviders();
}

it("keeps the loading frame and illustrates the empty list", async () => {
  let respond!: () => void;
  const waiting = new Promise<void>((resolve) => {
    respond = resolve;
  });
  const { container } = await projectPage(async () => {
    await waiting;
    return HttpResponse.json<ListedProject[]>([]);
  });
  expect(
    await screen.findByRole("heading", { name: "Project list" }),
  ).toBeVisible();
  expect(screen.getByRole("status", { name: /^Loading/u })).toBeVisible();
  respond();
  expect(
    await screen.findByRole("heading", { name: "Project list" }),
  ).toBeVisible();
  expect(
    await screen.findByRole("button", { name: "New project" }),
  ).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Import project file" }),
  ).toBeVisible();
  await accessible(container);
});

it("retries a failed load and shows exactly ten projects before the last page", async () => {
  const examples: ListedProject[] = Array.from({ length: 11 }, (_, index) => ({
    ...project,
    id: String(index),
    name: `Draft ${index + 1}`,
  }));
  const requests: number[] = [];
  let fails = true;
  const { container } = await projectPage(({ request }) => {
    if (fails) {
      fails = false;
      return error(500, "internal_error", "List could not load");
    }
    const search = new URL(request.url).searchParams;
    expect(search.get("newest_first")).toBe("true");
    const offset = Number(search.get("offset"));
    const limit = Number(search.get("limit"));
    requests.push(offset);
    return HttpResponse.json<ListedProject[]>(
      examples.slice(offset, offset + limit),
    );
  });
  const user = userEvent.setup();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "List could not load",
  );
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await screen.findByRole("button", { name: "Draft 10" });
  await waitFor(() =>
    expect(screen.getByRole("region", { name: "Project list" })).toHaveFocus(),
  );
  expect(screen.queryByRole("button", { name: "Draft 11" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Previous page" })).toBeNull();
  await accessible(container);
  await user.click(screen.getByRole("button", { name: "Next page" }));
  await screen.findByRole("button", { name: "Draft 11" });
  expect(screen.queryByRole("button", { name: "Next page" })).toBeNull();
  expect(screen.getByRole("button", { name: "Previous page" })).toBeVisible();
  expect(requests).toEqual([0, 10]);
});

it("preserves typed input on create failure and sends it to the outline after success", async () => {
  const create = vi.fn();
  server.use(
    http.post<PathParams, DefaultBodyType, DefaultBodyType>(
      endpoint,
      async ({ request }) => {
        create(await request.json());
        return create.mock.calls.length === 1
          ? error(422, "validation_failed", "Name rejected")
          : HttpResponse.json<Project>(
              { ...project, name: "Quiet harbor" },
              { status: 201 },
            );
      },
    ),
    http.get(url(`/api/projects/${project.id}`), () =>
      HttpResponse.json<Project>(project),
    ),
  );
  const { container } = await projectPage(() =>
    HttpResponse.json<ListedProject[]>([]),
  );
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "New project" }));
  const dialog = screen.getByRole("dialog", { name: "New project" });
  const field = within(dialog).getByRole("textbox", { name: "Project name" });
  await user.type(field, "Quiet harbor");
  expect(
    window.dispatchEvent(
      new Event("inkstage:before-asset-reload", { cancelable: true }),
    ),
  ).toBe(false);
  await accessible(container.ownerDocument.body);
  await user.click(within(dialog).getByRole("button", { name: "New project" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(
    "Name rejected",
  );
  expect(field).toHaveValue("Quiet harbor");
  expect(field).toHaveFocus();
  expect(create).toHaveBeenCalledTimes(1);
  await user.click(within(dialog).getByRole("button", { name: "New project" }));
  expect(
    await screen.findByRole("heading", { name: "Test outline" }),
  ).toBeVisible();
  expect(create).toHaveBeenLastCalledWith({
    name: "Quiet harbor",
    writing_language: "en",
  });
});

it("keeps the author on the account page if a pending create finishes after they leave", async () => {
  let finish: () => void = () => {};
  const pending = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const started = vi.fn();
  server.use(
    http.post(endpoint, async () => {
      started();
      await pending;
      return HttpResponse.json(project, { status: 201 });
    }),
    http.get(endpoint, () => HttpResponse.json([])),
  );
  mockSignedIn();
  let leave: () => void = () => {};
  function Probe() {
    const navigate = useNavigate();
    leave = () => void navigate("/me/account");
    return null;
  }
  await renderWithProviders({ probe: <Probe /> });
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "New project" }));
  await user.type(
    await screen.findByRole("textbox", { name: "Project name" }),
    "Quiet harbor{Enter}",
  );
  await waitFor(() => expect(started).toHaveBeenCalledOnce());
  act(leave);
  await screen.findByRole("heading", { name: "Account" });
  await act(async () => {
    const response = new Promise<void>((resolve) => {
      function received() {
        server.events.removeListener("response:mocked", received);
        resolve();
      }
      server.events.on("response:mocked", received);
    });
    finish();
    await response;
  });
  expect(screen.getByRole("heading", { name: "Account" })).toBeVisible();
});

it("renames only the name, deletes, forgets the remembered project and restores it", async () => {
  let active = true;
  let saved = project;
  const when = "2025-02-04T10:00:00Z";
  rememberProject(account.id, project.id);
  const calls = vi.fn();
  server.use(
    http.patch(url(`/api/projects/${project.id}`), async ({ request }) => {
      calls(await request.json());
      saved = { ...saved, name: "Quiet harbor" };
      return HttpResponse.json<Project>(saved);
    }),
    http.delete(url(`/api/projects/${project.id}`), () => {
      active = false;
      return new HttpResponse(null, { status: 204 });
    }),
    http.post(url(`/api/projects/${project.id}/restore`), () => {
      active = true;
      return HttpResponse.json<Project>(saved);
    }),
  );
  await projectPage(({ request }) => {
    const deleted = new URL(request.url).searchParams.get("deleted") === "true";
    return HttpResponse.json<ListedProject[]>(
      deleted
        ? active
          ? []
          : [{ ...saved, deleted_at: when }]
        : active
          ? [saved]
          : [],
    );
  });
  const user = userEvent.setup();
  await user.click(
    await screen.findByRole("button", { name: "Rename Sample project" }),
  );
  const rename = screen.getByRole("dialog", { name: "Rename project" });
  const name = within(rename).getByRole("textbox", { name: "Project name" });
  await user.clear(name);
  await user.type(name, "Quiet harbor");
  await user.click(within(rename).getByRole("button", { name: "Save" }));
  await screen.findByRole("button", { name: "Quiet harbor" });
  expect(calls).toHaveBeenCalledWith({ name: "Quiet harbor" });
  await user.click(screen.getByRole("button", { name: "Delete Quiet harbor" }));
  const removal = screen.getByRole("dialog", { name: "Delete Quiet harbor" });
  expect(within(removal).getByText(/restore it later/u)).toBeVisible();
  expect(
    within(removal).getByRole("button", { name: "Export project file first" }),
  ).toHaveAccessibleDescription(
    "The exported project file leaves out model keys, usage, help runs and their results, adoption records, and recently deleted items.",
  );
  await user.click(
    within(removal).getByRole("button", { name: "Delete project" }),
  );
  expect(await screen.findByText("Project deleted")).toBeVisible();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Recently deleted projects" }),
    ).toHaveFocus(),
  );
  expect(lastOpenedProject(account.id)).toBeNull();
  await user.click(
    screen.getByRole("button", { name: "Recently deleted projects" }),
  );
  await user.click(
    await screen.findByRole("button", { name: "Restore Quiet harbor" }),
  );
  await user.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Restore" }),
  );
  expect(
    await screen.findByRole("button", { name: "Quiet harbor" }),
  ).toBeVisible();
  expect(screen.getByText("Project restored")).toBeVisible();
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Recently deleted projects" }),
    ).toHaveFocus(),
  );
});

it("offers named writing languages first in Chinese and asks before discarding a name", async () => {
  mockSignedIn({ ...account, locale: "zh-CN" });
  server.use(http.get(endpoint, () => HttpResponse.json([])));
  await renderWithProviders({ browserLanguage: "zh-CN" });
  const user = userEvent.setup();
  const opener = await screen.findByRole("button", { name: "新建项目" });
  await user.click(opener);
  const dialog = await screen.findByRole("dialog", { name: "新建项目" });
  const select = within(dialog).getByRole("combobox", { name: "写作语言" });
  expect(within(select).getAllByRole("option")[0]).toHaveTextContent(
    "简体中文",
  );
  await user.selectOptions(select, "other");
  expect(
    within(dialog).getByRole("textbox", { name: "语言代码" }),
  ).toBeVisible();
  await user.type(
    within(dialog).getByRole("textbox", { name: "项目名" }),
    "潮声",
  );
  await user.keyboard("{Escape}");
  const discard = await screen.findByRole("dialog", { name: "舍弃修改？" });
  await user.click(within(discard).getByRole("button", { name: "舍弃修改" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(opener).toHaveFocus());
});

it.each(["Rename", "Delete"])(
  "refreshes a project deleted elsewhere after %s fails",
  async (action) => {
    let active = true;
    const missing = () => {
      active = false;
      return error(404, "not_found", "Resource not found");
    };
    server.use(
      http.patch(url(`/api/projects/${project.id}`), missing),
      http.delete(url(`/api/projects/${project.id}`), missing),
    );
    await projectPage(() => HttpResponse.json(active ? [project] : []));
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: `${action} ${project.name}` }),
    );
    const dialog = screen.getByRole("dialog");
    if (action === "Rename")
      await user.type(
        within(dialog).getByRole("textbox", { name: "Project name" }),
        " updated",
      );
    const button = within(dialog).getByRole("button", {
      name: action === "Rename" ? "Save" : "Delete project",
    });
    await user.click(button);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "This project has already been deleted.",
    );
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: project.name })).toBeNull(),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Recently deleted projects" }),
      ).toHaveFocus(),
    );
  },
);

it.each([
  [413, "import.too_large", "File is too large"],
  [422, "import.unsupported_version", "Update Inkstage and try again."],
  [422, "validation_failed", "Choose the .json file exported from Inkstage."],
])(
  "shows the %s %s import error inside the dialog",
  async (status, code, message) => {
    const uploaded = vi.fn();
    server.use(
      http.post(url("/api/projects/import"), async ({ request }) => {
        uploaded(await request.text());
        return error(status, code, message);
      }),
    );
    await projectPage(() => HttpResponse.json<ListedProject[]>([]));
    const user = userEvent.setup();
    await user.click(
      await screen.findByRole("button", { name: "Import project file" }),
    );
    const dialog = screen.getByRole("dialog");
    const file = projectFile();
    const input =
      within(dialog).getByLabelText<HTMLInputElement>("Project file");
    await user.upload(input, file);
    await user.click(
      within(dialog).getByRole("button", { name: "Import as new project" }),
    );
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(message);
    expect(input.files?.item(0)).toBe(file);
    expect(uploaded).toHaveBeenCalledOnce();
    expect(uploaded).toHaveBeenCalledWith("{}");
  },
);

it("shows import counts and dropped references and refreshes the project list", async () => {
  const itemId = "00000000-0000-4000-8000-000000000092";
  const sceneId = "00000000-0000-4000-8000-000000000093";
  const missingTarget = "44444444-0000-4000-8000-000000000010";
  const result: ImportResult = {
    project_id: project.id,
    counts: { outline_nodes: 2, entities: 1, ideas: 0, rules: 0 },
    dropped_references: [
      {
        record: "00000000-0000-4000-8000-000000000090",
        field: "entity_ids.0",
        target: "22222222-0000-4000-8000-000000000010",
      },
      {
        record: "00000000-0000-4000-8000-000000000091",
        field: "data.parent_place_id",
        target: "33333333-0000-4000-8000-000000000010",
      },
      {
        record: itemId,
        field: "data.initial_holder_id",
        target: missingTarget,
      },
      ...[
        "place_id",
        "brief.pov_id",
        "cast.0.character_id",
        "draft.parent_ids.0",
        "unknown.link",
      ].map((field) => ({ record: sceneId, field, target: missingTarget })),
      { record: missingTarget, field: "unknown.link", target: missingTarget },
    ],
  };
  let imported = false;
  server.use(
    http.post(url("/api/projects/import"), ({ request }) => {
      expect(new URL(request.url).searchParams.get("name")).toBe(
        "Fresh notebook",
      );
      imported = true;
      return HttpResponse.json<ImportResult>(result, { status: 201 });
    }),
  );
  await projectPage(() =>
    HttpResponse.json<ListedProject[]>(imported ? [project] : []),
  );
  const user = userEvent.setup();
  await user.click(
    await screen.findByRole("button", { name: "Import project file" }),
  );
  const dialog = screen.getByRole("dialog");
  await user.upload(
    within(dialog).getByLabelText("Project file"),
    projectFile(
      JSON.stringify({
        outline_nodes: [
          {
            id: "00000000-0000-4000-8000-000000000090",
            title: "Rain at the window",
          },
        ],
        entities: [
          {
            id: "00000000-0000-4000-8000-000000000091",
            name: "Old storehouse",
          },
          { id: itemId, name: "Copper lamp" },
        ],
        scenes: [{ id: sceneId, title: "Crossing the bridge" }],
      }),
    ),
  );
  await user.type(
    within(dialog).getByRole("textbox", { name: "Project name (optional)" }),
    "Fresh notebook",
  );
  await user.click(
    within(dialog).getByRole("button", { name: "Import as new project" }),
  );
  const done = await screen.findByRole("dialog", {
    name: "Imported “Fresh notebook”",
  });
  expect(within(done).getByText("Outline nodes · 2")).toBeVisible();
  expect(within(done).getByText("Ideas · 0")).toBeVisible();
  expect(within(done).getByText("Rules · 0")).toBeVisible();
  expect(within(done).queryByText(/Card revisions/u)).not.toBeInTheDocument();
  expect(
    within(done).getByText("Card 1 linked to “Rain at the window” is missing."),
  ).toBeVisible();
  expect(
    within(done).getByText(
      "The parent location of “Old storehouse” is missing.",
    ),
  ).toBeVisible();
  for (const label of [
    "The initial holder of the item “Copper lamp” is missing.",
    "The location of the scene “Crossing the bridge” is missing.",
    "The viewpoint character of the scene “Crossing the bridge” is missing.",
    "Character 1 in the cast of the scene “Crossing the bridge” is missing.",
    "Source version 1 for the draft of the scene “Crossing the bridge” is missing.",
    "A reference from “Crossing the bridge” could not be kept.",
    "A reference from an imported entry could not be kept.",
  ])
    expect(within(done).getByText(label)).toBeVisible();
  expect(done).not.toHaveTextContent(/unknown\.link|44444444|00000000/u);
  expect(
    within(done).getByRole("link", { name: "Open new project" }),
  ).toHaveAttribute("href", `/p/${project.id}`);
  await user.click(
    within(done).getByRole("button", { name: "Back to projects" }),
  );
  expect(
    await screen.findByRole("button", { name: project.name }),
  ).toBeVisible();
});

it("shows a success receipt without inventing missing counts", async () => {
  server.use(
    http.post(url("/api/projects/import"), () =>
      HttpResponse.json<ImportResult>(
        {
          project_id: project.id,
          counts: {},
          dropped_references: [],
        },
        { status: 201 },
      ),
    ),
  );
  await projectPage(() => HttpResponse.json([]));
  const user = userEvent.setup();
  await user.click(
    await screen.findByRole("button", { name: "Import project file" }),
  );
  const dialog = await screen.findByRole("dialog");
  await user.upload(
    within(dialog).getByLabelText("Project file"),
    projectFile(),
  );
  await user.click(
    within(dialog).getByRole("button", { name: "Import as new project" }),
  );
  const result = await screen.findByRole("dialog", {
    name: "Project imported",
  });
  expect(within(result).getByRole("status")).toHaveTextContent("Imported");
  expect(within(result).queryByRole("list")).not.toBeInTheDocument();
});

it("applies account language only on a successful save and reuses the password route", async () => {
  mockSignedIn();
  let accept = false;
  const patch = vi.fn();
  server.use(
    http.patch<PathParams, DefaultBodyType, DefaultBodyType>(
      url("/api/me"),
      async ({ request }) => {
        patch(await request.json());
        return accept
          ? HttpResponse.json<components["schemas"]["UserOutput"]>({
              ...account,
              locale: "zh-CN",
            })
          : error(500, "internal_error", "Could not save language");
      },
    ),
  );
  const { container, language } = await renderWithProviders({
    path: "/me/account",
  });
  const user = userEvent.setup();
  const select = await screen.findByRole("combobox", {
    name: "Interface language",
  });
  await user.selectOptions(select, "zh-CN");
  expect(language.language).toBe("en");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Could not save language",
  );
  expect(language.language).toBe("en");
  expect(select).toHaveValue("zh-CN");
  expect(select).toHaveFocus();
  accept = true;
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(language.language).toBe("zh-CN"));
  expect(await screen.findByRole("heading", { name: "账号" })).toBeVisible();
  expect(select).toHaveFocus();
  expect(patch).toHaveBeenLastCalledWith({ locale: "zh-CN" });
  await accessible(container);
  await user.click(screen.getByRole("link", { name: "修改密码" }));
  expect(
    await screen.findByRole("heading", { name: "修改密码" }),
  ).toBeVisible();
});
