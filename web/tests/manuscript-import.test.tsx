// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { File as NodeFile } from "node:buffer";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/scenes/scenes.route";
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

type Schema = components["schemas"];
const path = `/p/${project.id}/scenes`;
const scenesEndpoint = url(`/api/projects/${project.id}/scenes`);
const endpoint = url(`/api/projects/${project.id}/manuscript-import`);
const figures = {
  kept: 22,
  reported: 3,
  source: 25,
  added: 0,
  difference: 0,
} satisfies Schema["Figures"];
const first = {
  id: 1,
  kind: "chapter",
  heading: "Harbour bell",
  volume_heading: null,
  first_line: "The bridge was quiet.",
  place: { part: "text", line: 2 },
  figures,
} satisfies Schema["EntryPreview"];
const scene = {
  id: "imported-scene",
  title: "Harbour bell",
  narrative_pos: 1,
  revision: 1,
  status: "draft",
  chosen_version_id: "imported-version",
  chosen_unfinished: false,
  draft_differs: false,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  deleted_at: null,
} satisfies Schema["SceneSummary"];
const baseChoices: Schema["ImportChoices"] = {
  entries: [],
  marker: null,
  one_chapter: false,
  sections_as_chapters: false,
  after_scene_id: null,
};

function preview({
  entries = [first],
  difference = 0,
  encoding = "utf-8",
  token = "preview-token",
  fileHash = "file-hash",
  choices = baseChoices,
}: {
  entries?: Schema["EntryPreview"][];
  difference?: number;
  encoding?: Schema["ManuscriptEncoding"];
  token?: string;
  fileHash?: string;
  choices?: Schema["ImportChoices"];
} = {}): Schema["ManuscriptPreview"] {
  return {
    kind: "text",
    encoding,
    sample: ["The bridge was quiet.", "A bell rang."],
    file_hash: fileHash,
    token,
    import_id: "import-1",
    scenes: entries.map((entry, index) => ({
      entry_id: entry.id,
      title: entry.heading ?? "Untitled",
      part: 1,
      parts: 1,
      position: index + 1,
      place: entry.place,
    })),
    entries,
    choices,
    report: {
      figures: { ...figures, source: figures.source + difference, difference },
      entries,
      entries_with_difference: [],
      difference_outside_entries: difference,
      sections_inside_chapters: 0,
      findings: [
        {
          kind: "footnote",
          place: { part: "text", line: 3, end: 4, column: 7 },
          text: "Wind marks",
          characters: 3,
          occurrences: 1,
          entry_id: 1,
        },
      ],
    },
  };
}

function setup(rows: Schema["SceneSummary"][] = []) {
  mockProject();
  server.use(
    http.get(endpoint, () =>
      HttpResponse.json([] satisfies Schema["ManuscriptImportSummary"][]),
    ),
    http.get(scenesEndpoint, () => HttpResponse.json(rows)),
    http.get(`${scenesEndpoint}/:id`, () => error(404, "not_found")),
    http.get(url(`/api/projects/${project.id}/outline/nodes`), () =>
      HttpResponse.json({ tree: [], unplaced: [] }),
    ),
  );
}

const upload = (name = "bell.txt") =>
  fireEvent.change(screen.getByLabelText(/Word \(\.docx\)/u), {
    target: {
      files: [
        new File(["Chapter 1\nThe bridge was quiet."], name, {
          type: "text/plain",
        }),
      ],
    },
  });
async function click(name: string) {
  await waitFor(
    () => expect(screen.getByRole("button", { name })).toBeEnabled(),
    { timeout: 8_000 },
  );
  await userEvent.click(screen.getByRole("button", { name }));
}

async function throughSample() {
  upload();
  await click("Read the decoded text");
  expect(await screen.findByText("The bridge was quiet.")).toBeVisible();
  await click("Check chapter breaks");
}

useTestServer();
beforeAll(async () => {
  // MSW parses the multipart payload with Node's Request implementation.
  const request = new Request(url("/fixture"), {
    method: "POST",
    body: new URLSearchParams(),
  });
  vi.stubGlobal("FormData", (await request.formData()).constructor);
  vi.stubGlobal("File", NodeFile);
});
vi.setConfig({ testTimeout: 60_000 });
afterEach(() => window.sessionStorage.clear());

it(
  "shows every step, accepts the displayed difference and removes unchanged scenes",
  { timeout: 60_000 },
  async () => {
    const rows: Schema["SceneSummary"][] = [];
    setup(rows);
    const seen: Array<{
      token: FormDataEntryValue | null;
      difference: FormDataEntryValue | null;
    }> = [];
    const result = preview({ difference: 2 });
    result.report.findings[0]!.characters = 2;
    result.report.findings.push(
      {
        kind: "undefined_symbol",
        entry_id: 1,
        place: { part: "word/document.xml", paragraph: 4 },
        detail: "Invented: F0FF",
        characters: 1,
        occurrences: 1,
      },
      {
        kind: "undefined_number",
        entry_id: 1,
        place: { part: "word/document.xml", paragraph: 5 },
        detail: "17",
        characters: 0,
        occurrences: 1,
      },
    );
    result.report.findings.push(
      ...Array.from({ length: 41 }, (_, index): Schema["Finding"] => ({
        kind: "emphasis",
        place: { part: "text", line: index + 5 },
        entry_id: 1,
        detail: `Emphasis note ${index + 1}`,
        characters: 0,
        occurrences: 1,
      })),
    );
    server.use(
      http.post(`${endpoint}/preview`, () => HttpResponse.json(result)),
      http.post(endpoint, async ({ request }) => {
        const form = await request.formData();
        seen.push({
          token: form.get("token"),
          difference: form.get("accepted_difference"),
        });
        rows.push(scene);
        return HttpResponse.json(
          {
            import_id: "import-1",
            scene_ids: [scene.id],
            report: result.report,
            layout_changes: [],
          } satisfies Schema["ImportedManuscript"],
          { status: 201 },
        );
      }),
      http.delete(`${endpoint}/import-1`, () =>
        HttpResponse.json({
          removed_scene_ids: [],
          kept_scene_ids: [scene.id],
          layout_changes: [],
        } satisfies Schema["RemovedManuscript"]),
      ),
    );
    const { container } = await renderWithProviders({ path });
    await click("Import finished chapters");
    await accessible(container);
    upload();
    await click("Read the decoded text");
    expect(await screen.findByText("The bridge was quiet.")).toBeVisible();
    await accessible(container);
    await click("Check chapter breaks");
    await accessible(container);
    await click("Read the import report");
    expect(screen.getByText(/differ by 2/u)).toBeVisible();
    expect(screen.getByText(/cannot be assigned/u)).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "Text left out" }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { name: "Formatting and other notes" }),
    ).toBeVisible();
    await userEvent.click(screen.getByText(/Footnote · 1 item/u));
    await userEvent.click(screen.getByText(/Emphasis · 41 items/u));
    await userEvent.click(screen.getByText(/Unmapped Word symbol · 1 item/u));
    await userEvent.click(
      screen.getByText(/Unsupported automatic number · 1 item/u),
    );
    expect(
      await screen.findByText("Font Invented · symbol code F0FF"),
    ).toBeVisible();
    expect(await screen.findByText("Numbering definition 17")).toBeVisible();
    expect(await screen.findByText("Wind marks")).toBeVisible();
    expect(await screen.findByText("Emphasis note 40")).toBeVisible();
    expect(screen.queryByText("Emphasis note 41")).toBeNull();
    await click("Next page");
    expect(await screen.findByText("Emphasis note 41")).toBeVisible();
    expect(screen.getByText("Wind marks")).toBeVisible();
    await accessible(container);
    await click("Choose position");
    const plan = screen.getByRole("table", { name: "Planned scenes" });
    expect(
      within(plan).getByRole("rowheader", { name: scene.title }),
    ).toBeVisible();
    expect(within(plan).getByText("Line 2")).toBeVisible();
    expect(seen).toHaveLength(0);
    expect(
      screen.getByRole("button", { name: "Confirm import" }),
    ).toBeDisabled();
    await accessible(container);
    await userEvent.click(
      screen.getByRole("checkbox", { name: /difference of 2/u }),
    );
    await click("Confirm import");
    expect(
      await screen.findByRole("heading", { name: "1 scene imported" }),
    ).toBeVisible();
    expect(
      await screen.findByRole("button", { name: scene.title }),
    ).toBeVisible();
    expect(
      screen.getByText(
        "22 characters kept in scenes and headings, 3 listed in the report",
      ),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Save text" })).toBeVisible();
    expect(screen.getByText(/server does not save this report/u)).toBeVisible();
    expect(seen).toEqual([{ token: result.token, difference: "2" }]);
    await accessible(container);
    await click("Remove this import");
    await accessible(container);
    await click("Remove unchanged scenes");
    expect(await screen.findByText(scene.title)).toBeVisible();
  },
);

it("retries import history and offers removal of an earlier import", async () => {
  setup();
  let loads = 0;
  const remove = vi.fn(() =>
    HttpResponse.json({
      removed_scene_ids: [scene.id],
      kept_scene_ids: [],
      layout_changes: [],
    } satisfies Schema["RemovedManuscript"]),
  );
  server.use(
    http.get(endpoint, () =>
      ++loads === 1
        ? error(503, "unavailable", "Import history could not be loaded.")
        : HttpResponse.json([
            {
              import_id: "earlier-import",
              created_at: "2026-01-01T00:00:00Z",
              chapter_count: 2,
              remaining_chapter_count: 1,
              scene_count: 3,
              remaining_scene_count: 1,
            },
          ] satisfies Schema["ManuscriptImportSummary"][]),
    ),
    http.delete(`${endpoint}/earlier-import`, remove),
  );
  await renderWithProviders({ path });
  await click("Import finished chapters");
  expect(
    await screen.findByText("Import history could not be loaded."),
  ).toBeVisible();
  await click("Try again");
  const history = await screen.findByRole("region", {
    name: "Earlier imports",
  });
  expect(within(history).getByText(/2 chapters imported/u)).toBeVisible();
  expect(within(history).getByText("Scenes remaining (1 of 3)")).toBeVisible();
  await accessible();
  await click("Remove this import");
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText(/Imported .*1 scene remains/u)).toBeVisible();
  expect(
    within(dialog).getByText(/restore removed scenes from Recently deleted/u),
  ).toBeVisible();
  await click("Remove unchanged scenes");
  expect(await screen.findByText("1 unchanged scene removed.")).toBeVisible();
  expect(remove).toHaveBeenCalledTimes(1);
});

it("repreviews rejected tokens and recovers an uncertain confirmation with the same choices", async () => {
  setup([scene]);
  let previews = 0;
  let confirms = 0;
  const sent: Schema["ImportChoices"][] = [];
  server.use(
    http.post(`${endpoint}/preview`, async ({ request }) => {
      const form = await request.formData();
      const choices = JSON.parse(
        String(form.get("choices")),
      ) as Schema["ImportChoices"];
      sent.push(choices);
      return HttpResponse.json(
        preview({ choices, token: `preview-${Math.min(++previews, 3)}` }),
      );
    }),
    http.post(endpoint, async ({ request }) => {
      confirms++;
      if (confirms === 1)
        return error(
          409,
          "import.preview_changed",
          "The file or choices have changed.",
        );
      const form = await request.formData();
      expect(form.get("token")).toBe("preview-3");
      if (confirms === 2) return HttpResponse.error();
      return HttpResponse.json({
        import_id: "import-1",
        scene_ids: [scene.id],
        report: preview().report,
        layout_changes: [],
      } satisfies Schema["ImportedManuscript"]);
    }),
  );
  await renderWithProviders({ path });
  await click("Scene list actions");
  await userEvent.click(
    await screen.findByRole("menuitem", { name: "Import finished chapters" }),
  );
  await throughSample();
  await click("Edit heading");
  fireEvent.change(screen.getByRole("textbox", { name: "Chapter heading" }), {
    target: { value: "Bell in fog" },
  });
  expect(screen.getByText(/preview is out of date/u)).toBeVisible();
  expect(
    screen.getByRole("button", { name: "Read the import report" }),
  ).toBeDisabled();
  await click("Read the import report");
  await click("Choose position");
  await click("Confirm import");
  expect(
    await screen.findByText("The file or choices have changed."),
  ).toBeVisible();
  await click("Choose position");
  await click("Confirm import");
  expect(await screen.findByText(/server’s answer was lost/u)).toBeVisible();
  expect(
    screen.getByText("The earlier confirmation used this scene plan."),
  ).toBeVisible();
  expect(screen.queryByText("This import will create 1 scene.")).toBeNull();
  expect(screen.queryByRole("button", { name: "Confirm import" })).toBeNull();
  expect(
    screen.getByRole("button", { name: "Recover import result" }),
  ).toBeEnabled();
  expect(screen.queryByText(/Check whether the change was saved/u)).toBeNull();
  expect(confirms).toBe(2);
  expect(sent.at(-1)?.entries).toEqual([
    { id: 1, heading: "Bell in fog", merge: false, placement: "scene" },
  ]);
  expect(Object.values(sessionStorage).join("\n")).not.toContain("preview-3");
  await click("Back to scenes");
  await click("Leave import");
  await click("Scene list actions");
  await userEvent.click(
    await screen.findByRole("menuitem", { name: "Import finished chapters" }),
  );
  await throughSample();
  await click("Read the import report");
  await click("Choose position");
  expect(confirms).toBe(2);
  await click("Recover import result");
  expect(
    await screen.findByRole("heading", { name: "1 scene imported" }),
  ).toBeVisible();
  expect(confirms).toBe(3);
});

it("keeps five hundred chapter entries paginated and retries a failed preview", async () => {
  setup();
  const entries = Array.from({ length: 500 }, (_, index) => ({
    ...first,
    id: index + 1,
    heading: `Harbour bell ${index + 1}`,
    place: { part: "text", line: index * 3 + 1 },
  }));
  const checks = vi
    .fn()
    .mockReturnValueOnce(
      error(422, "import.encoding_invalid", "This encoding could not be read."),
    )
    .mockImplementation(() => {
      const result = preview({ entries });
      for (const id of [25, 26, 499]) {
        result.report.findings.push({
          kind: "doubtful_heading",
          entry_id: id,
          place: entries[id - 1]!.place,
          characters: 0,
          occurrences: 1,
        });
      }
      return HttpResponse.json(result);
    });
  server.use(http.post(`${endpoint}/preview`, checks));
  await renderWithProviders({ path });
  await click("Import finished chapters");
  upload();
  await click("Read the decoded text");
  expect(
    await screen.findByText("This encoding could not be read."),
  ).toBeVisible();
  await accessible();
  fireEvent.change(screen.getByRole("combobox", { name: "Encoding" }), {
    target: { value: "big5" },
  });
  expect(await screen.findByText("The bridge was quiet.")).toBeVisible();
  await click("Check chapter breaks");
  expect(screen.getAllByRole("checkbox")).toHaveLength(25);
  expect(
    screen.getByText("500 entries · 3 to review · 0 left out"),
  ).toBeVisible();
  await click("Next finding");
  expect(
    screen.getByText(/Possible chapter split error · Line 73/u),
  ).toBeVisible();
  expect(
    screen.getByRole("checkbox", { name: "Include Harbour bell 26" }),
  ).toBeVisible();
  await click("Next finding");
  expect(screen.getByText("Entries 26–50 of 500")).toBeVisible();
  expect(
    screen.getByRole("checkbox", { name: "Include Harbour bell 25" }),
  ).toBeVisible();
  await click("Next finding");
  expect(screen.getByText("Entries 476–500 of 500")).toBeVisible();
  expect(
    screen.getByText(/Possible chapter split error · Line 1,495/u),
  ).toBeVisible();
  await click("Previous finding");
  expect(screen.getByText("Entries 26–50 of 500")).toBeVisible();
  fireEvent.change(
    within(screen.getByRole("navigation", { name: "List pages" })).getByRole(
      "combobox",
    ),
    { target: { value: "19" } },
  );
  expect(
    screen.getByRole("checkbox", { name: "Include Harbour bell 500" }),
  ).toBeVisible();
  expect(screen.getAllByRole("checkbox")).toHaveLength(25);
});

it("restores the earlier file and its choices after selecting a different file", async () => {
  setup();
  const submitted: { file: string; choices: Schema["ImportChoices"] }[] = [];
  server.use(
    http.post(`${endpoint}/preview`, async ({ request }) => {
      const form = await request.formData();
      const file = form.get("file");
      if (!file || typeof file === "string") throw new Error("Expected a file");
      const choices = JSON.parse(
        String(form.get("choices")),
      ) as Schema["ImportChoices"];
      submitted.push({ file: file.name, choices });
      return HttpResponse.json(
        preview({
          choices,
          token: `preview-${submitted.length}`,
          fileHash: file.name,
        }),
      );
    }),
  );
  await renderWithProviders({ path });
  await click("Import finished chapters");
  await throughSample();
  await click("Edit heading");
  fireEvent.change(screen.getByRole("textbox", { name: "Chapter heading" }), {
    target: { value: "Bell in fog" },
  });
  await click("Read the import report");
  await click("Previous step");
  await click("Previous step");
  await click("Previous step");
  upload("new.txt");
  await click("Read the decoded text");
  await click("Check chapter breaks");
  expect(submitted.at(-1)).toMatchObject({
    file: "new.txt",
    choices: { entries: [] },
  });
  await click("Previous step");
  await click("Previous step");
  await click("Return to bell.txt and its choices");
  await click("Read the decoded text");
  await click("Check chapter breaks");
  expect(submitted.at(-1)).toMatchObject({
    file: "bell.txt",
    choices: { entries: [{ id: 1, heading: "Bell in fog" }] },
  });
});

it("restores tab choices only after verifying the reselected file and keeps the manuscript out of storage", async () => {
  setup();
  const submitted: Schema["ImportChoices"][] = [];
  server.use(
    http.post(`${endpoint}/preview`, async ({ request }) => {
      const form = await request.formData();
      const choices = JSON.parse(
        String(form.get("choices")),
      ) as Schema["ImportChoices"];
      submitted.push(choices);
      return HttpResponse.json(preview({ choices }));
    }),
  );
  await renderWithProviders({ path });
  await click("Import finished chapters");
  await throughSample();
  await click("Edit heading");
  fireEvent.change(screen.getByRole("textbox", { name: "Chapter heading" }), {
    target: { value: "Bell through the mist" },
  });
  const payload = Object.values(window.sessionStorage).join("\n");
  expect(payload).toContain("Bell through the mist");
  expect(payload).not.toContain("The bridge was quiet.");
  expect(payload).not.toContain("Wind marks");
  expect(payload).not.toContain("bell.txt");
  expect(payload).not.toContain("preview-token");
  await click("Back to scenes");
  await click("Leave import");
  await click("Import finished chapters");
  upload();
  await click("Read the decoded text");
  await click("Check chapter breaks");
  expect(
    screen.getByRole("checkbox", { name: "Include Bell through the mist" }),
  ).toBeVisible();
  expect(submitted.slice(-2).map(({ entries }) => entries)).toEqual([
    [],
    [
      {
        id: 1,
        heading: "Bell through the mist",
        merge: false,
        placement: "scene",
      },
    ],
  ]);
});

it("keeps in-memory edits and warns when the browser refuses tab storage", async () => {
  setup();
  server.use(
    http.post(`${endpoint}/preview`, () => HttpResponse.json(preview())),
  );
  await renderWithProviders({ path });
  await click("Import finished chapters");
  await throughSample();
  await click("Edit heading");
  const deny = vi
    .spyOn(Object.getPrototypeOf(window.sessionStorage), "setItem")
    .mockImplementation(() => {
      throw new Error("Storage is full");
    });
  try {
    fireEvent.change(screen.getByRole("textbox", { name: "Chapter heading" }), {
      target: { value: "Bell on the quay" },
    });
    expect(
      screen.getByRole("textbox", { name: "Chapter heading" }),
    ).toHaveValue("Bell on the quay");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The browser could not keep the import choices",
    );
    await click("Back to scenes");
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "Leaving will clear them.",
    );
  } finally {
    deny.mockRestore();
  }
});
