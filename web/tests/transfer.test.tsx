// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import "../src/features/transfer/transfer.route";
import type { components } from "../src/api/schema";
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

useTestServer();
beforeEach(() => {
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  server.use(
    http.get(url("/api/extensions"), () => HttpResponse.json([])),
    http.post(url(exportPath + "/ticket"), () =>
      HttpResponse.json({ ticket: "sample-ticket" }, { status: 201 }),
    ),
  );
});
afterEach(() => {
  vi.restoreAllMocks();
});
const page = `/p/${project.id}/transfer`;
const exportPath = `/api/projects/${project.id}/export`;
const outlinePath = `/api/projects/${project.id}/outline/nodes`;
const cardsPath = `/api/projects/${project.id}/entities`;
const copyId = "00000000-0000-4000-8000-000000000004";
const nativeDownload = () =>
  vi.mocked(HTMLAnchorElement.prototype.click).mock.contexts.at(-1) as
    HTMLAnchorElement | undefined;

async function renderTransfer() {
  mockProject();
  const user = userEvent.setup();
  await renderWithProviders({ path: page });
  await screen.findByRole("heading", { name: "Import and export" });
  return user;
}

const extensionNotice =
  "The project file omits add-on results. Export them from their own screens.";

test("reports stored extension results on the transfer screen", async () => {
  server.use(
    http.get(url("/api/extensions"), () =>
      HttpResponse.json([
        { name: "notes", features: ["notes.read"], stores_project_data: false },
        { name: "index", features: ["index.read"], stores_project_data: true },
      ]),
    ),
  );
  await renderTransfer();
  expect(await screen.findByText(extensionNotice)).toBeVisible();
});

test.each(["empty", "no stored results", "unreachable", "unreadable"])(
  "lets the reader export without an extension notice when discovery is %s",
  async (state) => {
    const discover = vi.fn(() => {
      if (state === "unreachable") return HttpResponse.error();
      if (state === "unreadable") return HttpResponse.json({ extensions: [] });
      return HttpResponse.json(
        state === "empty"
          ? []
          : [
              {
                name: "notes",
                features: ["notes.read"],
                stores_project_data: false,
              },
            ],
      );
    });
    server.use(
      http.get(url("/api/extensions"), discover),
      http.get(url(exportPath), () => HttpResponse.text("sample")),
    );
    const user = await renderTransfer();
    await user.click(
      screen.getByRole("button", { name: "Download project file" }),
    );
    expect(await screen.findByText("Download requested.")).toBeVisible();
    expect(discover).toHaveBeenCalledOnce();
    expect(screen.queryByText(extensionNotice)).toBeNull();
  },
);

test("downloads Markdown from the GET address and points to both import screens", async () => {
  const probe = vi.fn(({ request }: { request: Request }) => {
    expect(new URL(request.url).searchParams.get("ticket")).toBe(
      "sample-probe-ticket",
    );
    return HttpResponse.text("sample");
  });
  let issued = 0;
  const issue = vi.fn(async ({ request }: { request: Request }) => {
    expect(await request.json()).toEqual({
      query: "format=markdown&scope=project",
    });
    const ticket = ++issued === 1 ? "sample-probe-ticket" : "sample-ticket";
    return HttpResponse.json({ ticket }, { status: 201 });
  });
  server.use(
    http.get(url(exportPath), probe),
    http.post(url(exportPath + "/ticket"), issue),
  );
  const user = await renderTransfer();
  expect(screen.getByText(/help runs and their results/)).toBeVisible();
  expect(
    screen.getByRole("link", { name: "Import a project file" }),
  ).toHaveAttribute("href", "/projects");
  expect(screen.getByRole("link", { name: "Import outline" })).toHaveAttribute(
    "href",
    `/p/${project.id}`,
  );
  const format = screen.getByRole("combobox", { name: "File format" });
  await user.selectOptions(format, "markdown");
  expect(screen.queryByRole("checkbox", { name: /history/ })).toBeNull();
  expect(document.querySelector("a[download]")).toBeNull();
  expect(format).toHaveAccessibleDescription(/includes hidden card text/);
  await user.click(screen.getByRole("button", { name: "Download Markdown" }));
  expect(await screen.findByText("Download requested.")).toBeVisible();
  const link = nativeDownload();
  expect(link).toHaveAttribute(
    "href",
    `${exportPath}?format=markdown&scope=project&ticket=sample-ticket`,
  );
  expect(link).toHaveAttribute("download");
  expect(link).toHaveAttribute("referrerpolicy", "no-referrer");
  expect(issue).toHaveBeenCalledTimes(2);
  expect(probe).toHaveBeenCalledTimes(1);
  await accessible();
});

test("checks the headers without reading the export and still offers an oversized file", async () => {
  const probe = vi.fn(({ request }: { request: Request }) => {
    expect(Object.fromEntries(new URL(request.url).searchParams)).toEqual({
      format: "bundle",
      scope: "project",
      history: "true",
      ticket: "sample-ticket",
    });
    return HttpResponse.text("invented stream", {
      headers: { "Inkstage-Import-Exceeds": "bytes" },
    });
  });
  server.use(http.get(url(exportPath), probe));
  const user = await renderTransfer();
  await user.click(screen.getByRole("checkbox", { name: /history/ }));
  await user.click(
    screen.getByRole("button", { name: "Download project file" }),
  );
  expect(await screen.findByText(/too large to import/)).toBeVisible();
  expect(screen.getByText("The file is over 20 MiB.")).toBeVisible();
  expect(probe).toHaveBeenCalledTimes(1);
  expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Download anyway" }));
  expect(await screen.findByText("Download requested.")).toBeVisible();
  expect(nativeDownload()).toHaveAttribute(
    "href",
    `${exportPath}?format=bundle&scope=project&history=true&ticket=sample-ticket`,
  );
  expect(probe).toHaveBeenCalledTimes(2);
  expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledTimes(1);
  await accessible();
  await user.click(screen.getByRole("checkbox", { name: /history/ }));
  expect(screen.queryByText(/too large to import/)).toBeNull();
  expect(
    screen.getByRole("button", { name: "Download project file" }),
  ).toBeEnabled();
});

test("reports an export check failure in place and only retries on request", async () => {
  const probe = vi
    .fn()
    .mockImplementationOnce(() =>
      error(404, "not_found", "Sample file unavailable"),
    )
    .mockImplementationOnce(() => HttpResponse.text("invented"));
  server.use(http.get(url(exportPath), probe));
  const user = await renderTransfer();
  await user.click(
    screen.getByRole("button", { name: "Download project file" }),
  );
  expect(await screen.findByText("Sample file unavailable")).toBeVisible();
  expect(probe).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Download requested.")).toBeVisible();
  expect(probe).toHaveBeenCalledTimes(2);
});

const parentId = "00000000-0000-4000-8000-000000000005";
const childId = "00000000-0000-4000-8000-000000000006";
const unplacedId = "00000000-0000-4000-8000-000000000007";
const nodeFields = {
  created_at: project.created_at,
  updated_at: project.updated_at,
  state: "rough",
  pinned: false,
  revision: 1,
  origin_item_id: null,
} as const;
const outline = {
  tree: [
    {
      ...nodeFields,
      id: parentId,
      parent_id: null,
      position: 1,
      title: "Old Station",
      children: [
        {
          ...nodeFields,
          id: childId,
          parent_id: parentId,
          position: 1,
          title: "Find the Lantern",
          children: [],
        },
      ],
    },
  ],
  unplaced: [
    {
      ...nodeFields,
      id: unplacedId,
      parent_id: null,
      position: null,
      title: "Late Arrival",
      children: [],
    },
  ],
} satisfies components["schemas"]["OutlineTree"];

test("selects an outline node in tree order and exports its subtree", async () => {
  server.use(
    http.get(url(outlinePath), () => HttpResponse.json(outline)),
    http.get(url(exportPath), () => error(404, "not_found")),
  );
  const user = await renderTransfer();
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Export scope" }),
    "node",
  );
  expect(
    screen.getByRole("button", { name: "Download project file" }),
  ).toBeDisabled();
  const list = within(screen.getByRole("region", { name: "Outline nodes" }));
  await list.findByRole("button", { name: "Find the Lantern" });
  expect(
    list.getAllByRole("button").map((button) => button.textContent?.trim()),
  ).toEqual(["Old Station", "Find the Lantern", "Late Arrival"]);
  const search = screen.getByRole("searchbox", {
    name: "Search outline titles",
  });
  await user.type(search, "lantern");
  expect(list.queryByRole("button", { name: "Old Station" })).toBeNull();
  await user.click(list.getByRole("button", { name: "Find the Lantern" }));
  await user.selectOptions(
    screen.getByRole("combobox", { name: "File format" }),
    "markdown",
  );
  expect(
    screen.getByText("1 selected: Old Station › Find the Lantern"),
  ).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Download Markdown" }));
  expect(await screen.findByText(/node is no longer available/)).toBeVisible();
  expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  await user.clear(search);
  expect(
    list.getByRole("button", { name: "Find the Lantern" }),
  ).toHaveAttribute("aria-current", "true");
  await user.click(screen.getByRole("button", { name: "Clear selection" }));
  expect(search).toHaveFocus();
  expect(
    screen.getByRole("button", { name: "Download Markdown" }),
  ).toBeDisabled();
  await accessible();
});

test("announces loading and recovers from an outline read failure to an empty list", async () => {
  let finish: ((response: Response) => void) | undefined;
  const failingRequest = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const load = vi
    .fn()
    .mockImplementationOnce(() => failingRequest)
    .mockImplementationOnce(() =>
      HttpResponse.json({
        tree: [],
        unplaced: [],
      } satisfies components["schemas"]["OutlineTree"]),
    );
  server.use(http.get(url(outlinePath), load));
  const user = await renderTransfer();
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Export scope" }),
    "node",
  );
  const region = within(screen.getByRole("region", { name: "Outline nodes" }));
  expect(region.getByRole("status", { name: "Loading…" })).toBeVisible();
  finish?.(error(404, "not_found", "Sample outline unavailable"));
  expect(await screen.findByText("Sample outline unavailable")).toBeVisible();
  expect(load).toHaveBeenCalledTimes(1);
  await accessible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(
    await screen.findByText("This project has no outline nodes yet."),
  ).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Download project file" }),
  ).toBeDisabled();
  await accessible();
});

function card(
  id: string,
  name: string,
  kind: components["schemas"]["EntityKind"],
): components["schemas"]["EntityOutput"] {
  return {
    id,
    name,
    kind,
    project_id: project.id,
    aliases: [],
    created_at: project.created_at,
    updated_at: project.updated_at,
    data: {},
    provenance: null,
    revision: 1,
    secret: false,
    sources: [],
    summary: null,
  };
}

test("keeps chosen cards across searches and repeats each card ID in both export requests", async () => {
  const mapId = "00000000-0000-4000-8000-000000000008";
  const stationId = "00000000-0000-4000-8000-000000000009";
  const map = card(mapId, "Harbor Map", "item");
  const station = {
    ...card(stationId, "Old Station", "place"),
    aliases: ["Dock Stop"],
    summary: "Near the harbor",
  };
  const otherStation = {
    ...card("00000000-0000-4000-8000-00000000000a", "Old Station", "place"),
    aliases: ["Dock Line"],
    summary: "Beyond the hills",
  };
  const load = vi.fn(({ request }: { request: Request }) => {
    const query = new URL(request.url).searchParams;
    expect(query.get("limit")).toBe("21");
    expect(query.get("offset")).toBe("0");
    const kind = query.get("kind");
    const search = query.get("q");
    return HttpResponse.json(
      [map, station, otherStation].filter(
        (result) =>
          (!kind || result.kind === kind) &&
          (!search ||
            [result.name, ...result.aliases].some((value) =>
              value.toLowerCase().includes(search.toLowerCase()),
            )),
      ),
    );
  });
  const probe = vi.fn(({ request }: { request: Request }) => {
    const query = new URL(request.url).searchParams;
    expect(query.get("scope")).toBe("entities");
    expect(query.getAll("entity_id")).toEqual([mapId, stationId]);
    return HttpResponse.text("sample project file");
  });
  server.use(http.get(url(cardsPath), load), http.get(url(exportPath), probe));
  const user = await renderTransfer();
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Export scope" }),
    "entities",
  );
  expect(
    screen.getByRole("button", { name: "Download project file" }),
  ).toBeDisabled();
  await user.click(await screen.findByRole("button", { name: "Harbor Map" }));
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Card type" }),
    "place",
  );
  fireEvent.change(screen.getByRole("searchbox", { name: "Search cards" }), {
    target: { value: "dock" },
  });
  expect(
    await screen.findByRole("button", {
      name: /Old Station Also called Dock Line · Beyond the hills/u,
    }),
  ).toBeVisible();
  await user.click(
    screen.getByRole("button", {
      name: /Old Station Also called Dock Stop · Near the harbor/u,
    }),
  );
  const selected = within(screen.getByRole("list", { name: "Selected cards" }));
  expect(selected.getByText("Harbor Map")).toBeVisible();
  expect(selected.getByText("Old Station")).toBeVisible();
  await user.click(
    screen.getByRole("button", { name: "Download project file" }),
  );
  expect(await screen.findByText("Download requested.")).toBeVisible();
  const href = nativeDownload()?.getAttribute("href") ?? "";
  const native = new URL(href, window.location.origin).searchParams;
  expect(native.getAll("entity_id")).toEqual([mapId, stationId]);
  expect(native.get("ticket")).toBe("sample-ticket");
  expect(probe).toHaveBeenCalledTimes(1);
  expect(
    load.mock.calls.some(
      ([{ request }]) => new URL(request.url).searchParams.get("q") === "dock",
    ),
  ).toBe(true);
});

test("pages card search using a look-ahead row and can recover from a failed page", async () => {
  const first = Array.from({ length: 21 }, (_, index) =>
    card(
      `00000000-0000-4000-8000-${String(index + 10).padStart(12, "0")}`,
      `Harbor card ${index + 1}`,
      "lore",
    ),
  );
  let secondPageAttempts = 0;
  const load = vi.fn(({ request }: { request: Request }) => {
    if (new URL(request.url).searchParams.get("offset") === "0")
      return HttpResponse.json(first);
    secondPageAttempts += 1;
    return secondPageAttempts === 1
      ? error(404, "not_found", "Sample card page unavailable")
      : HttpResponse.json(first.slice(-1));
  });
  server.use(http.get(url(cardsPath), load));
  const user = await renderTransfer();
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Export scope" }),
    "entities",
  );
  await user.click(
    await screen.findByRole("button", { name: /^Harbor card 1$/u }),
  );
  expect(screen.queryByRole("button", { name: "Harbor card 21" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Next page" }));
  expect(await screen.findByText("Sample card page unavailable")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(
    await screen.findByRole("button", { name: "Harbor card 21" }),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Next page" })).toBeNull();
  expect(screen.getByRole("button", { name: "Previous page" })).toBeVisible();
  expect(
    within(screen.getByRole("list", { name: "Selected cards" })).getByText(
      "Harbor card 1",
    ),
  ).toBeVisible();
});

test("creates a named copy through the import route", async () => {
  const bundle = { format_version: 1, project: { name: project.name } };
  const imported = {
    project_id: copyId,
    counts: {},
    dropped_references: [],
  } satisfies components["schemas"]["ImportResult"];
  const upload = vi.fn(async ({ request }: { request: Request }) => {
    expect(new URL(request.url).searchParams.get("name")).toBe("Another plot");
    expect(request.headers.get("content-type")).toBe("application/json");
    expect(await request.json()).toEqual(bundle);
    return HttpResponse.json(imported, { status: 201 });
  });
  server.use(
    http.get(url(exportPath), () => HttpResponse.json(bundle)),
    http.post(url("/api/projects/import"), upload),
  );
  const user = await renderTransfer();
  await user.click(screen.getByRole("button", { name: /Make a copy/ }));
  const dialog = within(await screen.findByRole("dialog"));
  await accessible();
  const copyName = dialog.getByRole("textbox", { name: "New project name" });
  await user.type(copyName, project.name);
  await user.click(dialog.getByRole("button", { name: "Create copy" }));
  expect(
    await dialog.findByText(
      "Give the copy a different name from this project.",
    ),
  ).toBeVisible();
  expect(upload).not.toHaveBeenCalled();
  await user.clear(copyName);
  await user.type(copyName, "Another plot");
  await user.click(dialog.getByRole("button", { name: "Create copy" }));
  expect(
    await screen.findByRole("link", { name: "Open the copy" }),
  ).toHaveAttribute("href", `/p/${copyId}`);
  expect(screen.getByText("Created “Another plot”.")).toBeVisible();
  expect(upload).toHaveBeenCalledTimes(1);
});

test.each(["exceeds", "refused", "write failure"] as const)(
  "keeps copy errors inside the dialog (%s)",
  async (kind) => {
    const upload = vi.fn(() =>
      kind === "refused"
        ? error(422, "validation_failed", "The file was refused.")
        : HttpResponse.error(),
    );
    server.use(
      http.get(url(exportPath), () =>
        HttpResponse.json(
          {},
          {
            headers:
              kind === "exceeds" ? { "Inkstage-Import-Exceeds": "rules" } : {},
          },
        ),
      ),
      http.post(url("/api/projects/import"), upload),
    );
    const user = await renderTransfer();
    await user.click(screen.getByRole("button", { name: /Make a copy/ }));
    const dialog = within(await screen.findByRole("dialog"));
    const input = dialog.getByRole("textbox", { name: "New project name" });
    await user.type(input, "Another plot");
    const confirm = dialog.getByRole("button", { name: "Create copy" });
    await user.click(confirm);
    await dialog.findByRole("alert");
    expect(input).toHaveValue("Another plot");
    if (kind === "exceeds") {
      expect(dialog.getByText(/No copy was created/)).toBeVisible();
      expect(upload).not.toHaveBeenCalled();
    } else if (kind === "refused") {
      expect(
        dialog.getByText(/No copy was created.*The file was refused/),
      ).toBeVisible();
      expect(upload).toHaveBeenCalledTimes(1);
    } else {
      expect(
        dialog.getByRole("link", { name: "Check the project list" }),
      ).toBeVisible();
      expect(dialog.getByText(/A copy may already exist/)).toBeVisible();
      expect(confirm).toBeDisabled();
      await user.click(confirm);
      expect(upload).toHaveBeenCalledTimes(1);
    }
    await accessible();
  },
);
