// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, it } from "vitest";
import type { components } from "../src/api/schema";
import "../src/features/book/book.route";
import {
  accessible,
  mockProject,
  project,
  renderWithProviders,
  server,
  url,
  useTestServer,
} from "./support";

type Schema = components["schemas"];
const root = `/api/projects/${project.id}`;
const output = root + "/outputs/novel";
const route = `/p/${project.id}/book`;

function fixture(count: number, changes: Schema["LayoutChange"][] = []) {
  const chapters = Array.from(
    { length: count },
    (_, index) =>
      ({
        id: `scene-${index + 1}`,
        title: `Harbour scene ${index + 1}`,
        narrative_pos: index + 1,
        revision: 1,
        status: "idea",
        chosen_version_id: null,
        chosen_unfinished: false,
        draft_differs: false,
        deleted_at: null,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      }) satisfies Schema["SceneSummary"],
  );
  const initial: Schema["LayoutResponse"] = {
    settings: {
      form: "novel",
      schema_version: 1,
      author: "",
      synopsis: "",
      note: "",
      chapter_word: "章",
      volume_word: "卷",
      empty_line_between_paragraphs: false,
      paragraph_indent: true,
      word_chapter_page_break: true,
      numerals: "chinese",
      starting_number: 1,
      missing_text: "placeholder",
      scene_break: "empty_line",
      text_encoding: "utf-8",
    },
    marks: [],
    revision: 0,
    layout_changes: changes,
  };
  let state = initial;
  mockProject();
  server.use(
    http.get(url(root + "/scenes"), () => HttpResponse.json(chapters)),
    http.get(url("/api/outputs"), () =>
      HttpResponse.json([
        {
          id: "novel",
          text_format: "prose",
          inputs: ["scenes", "layout"],
          capabilities: [],
          formats: ["txt", "epub"],
        },
      ] satisfies Schema["OutputInfo"][]),
    ),
    http.get(url(output + "/layout"), () => HttpResponse.json(state)),
    http.put(url(output + "/layout"), async ({ request }) => {
      const layout = (await request.json()) as Schema["LayoutRequest"];
      expect(layout.revision).toBe(state.revision);
      state = { ...layout, revision: state.revision + 1, layout_changes: [] };
      return HttpResponse.json(state);
    }),
    http.get(url(output + "/report"), () =>
      HttpResponse.json({
        contents: chapters.map(({ id }, index) => ({
          scene_id: id,
          scenes: [id],
          heading: `Chapter ${index + 1}`,
          volume_id: null,
          volume_heading: null,
        })),
        not_chosen: chapters.map(({ id }) => id),
        characters: 0,
        layout_revision: state.revision,
        missing_text:
          state.settings.form === "novel"
            ? state.settings.missing_text
            : "placeholder",
      } satisfies Schema["OutputReport"]),
    ),
  );
  return () => state;
}

useTestServer();

it.each([false, true])(
  "offers the imported heading as a layout draft (from scene notice: %s)",
  async (fromScene) => {
    const original = {
      scene_id: "scene-2",
      start: "volume",
      heading: "Chapter 2 Lanterns",
      volume_heading: "Volume 1 Harbour",
      numbered: true,
      left_out: false,
    } satisfies Schema["LayoutMark"];
    const read = fixture(2, [
      {
        form: "novel",
        code: "import_start_available",
        scene_id: original.scene_id,
        chapter: original.heading,
        original_mark: original,
      },
    ]);
    const user = userEvent.setup();
    await renderWithProviders({
      path: fromScene ? `${route}?scene=scene-2&restoreHeading=1` : route,
    });
    if (!fromScene) {
      await user.click(
        await screen.findByRole("button", { name: "Restore original heading" }),
      );
    }
    const dialog = await screen.findByRole("dialog", {
      name: "Restore original heading",
    });
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));
    expect(read().marks).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Save layout" }));
    expect(await screen.findByText("Layout saved.")).toBeVisible();
    expect(read().marks).toEqual([original]);
    expect(
      screen.queryByRole("button", { name: "Restore original heading" }),
    ).toBeNull();
  },
);

it("shows the empty book and only the formats in the registry", async () => {
  fixture(0);
  const { container } = await renderWithProviders({ path: route });
  expect(await screen.findByText("This book has no scenes yet.")).toBeVisible();
  expect(await screen.findByRole("button", { name: /^EPUB/u })).toBeVisible();
  expect(screen.queryByRole("button", { name: /^Word/u })).toBeNull();
  expect(screen.queryByRole("button", { name: "Save layout" })).toBeNull();
  await accessible(container);
});

it("keeps 500 chapters in reading order and moves the controls with keyboard focus", async () => {
  fixture(500);
  await renderWithProviders({ path: route });
  const contents = await screen.findByRole("region", { name: "Book" });
  const first = contents.querySelector<HTMLButtonElement>(
    "#book-scene-scene-1 [data-book-row] button",
  )!;
  const last = contents.querySelector<HTMLButtonElement>(
    "#book-scene-scene-500 [data-book-row] button",
  )!;
  expect(first).toHaveTextContent("Harbour scene 1");
  expect(last).toHaveTextContent("Harbour scene 500");
  expect(contents.querySelectorAll("h3")).toHaveLength(500);
  expect(
    within(first.closest("li")!).getByRole("button", { name: "Leave out" }),
  ).toBeVisible();
  first.focus();
  fireEvent.keyDown(first, { key: "End" });
  expect(last).toHaveFocus();
  expect(
    within(last.closest("li")!).getByRole("button", { name: "Leave out" }),
  ).toBeVisible();
});

it("saves draft marks and settings together using the layout revision", async () => {
  const read = fixture(2);
  const user = userEvent.setup();
  await renderWithProviders({ path: route });
  const contents = await screen.findByRole("region", { name: "Book" });
  const first = within(contents).getByRole("button", {
    name: /^Harbour scene 1$/u,
  });
  await user.click(first);
  await user.click(screen.getByRole("button", { name: "Leave out" }));
  expect(read().revision).toBe(0);
  expect(screen.queryByRole("button", { name: "Open draft" })).toBeNull();
  await user.click(screen.getByText("Layout", { exact: true }));
  await user.type(
    screen.getByRole("textbox", { name: "Book title" }),
    "Ferry lights",
  );
  await user.click(screen.getByRole("button", { name: "Save layout" }));
  expect(await screen.findByText("Layout saved.")).toBeVisible();
  expect(read()).toMatchObject({
    revision: 1,
    marks: [{ scene_id: "scene-1", left_out: true }],
    settings: { title: "Ferry lights" },
  });
});

it("shows an applied heading as unsaved before it is written", async () => {
  const read = fixture(2);
  const user = userEvent.setup();
  await renderWithProviders({ path: route });
  const book = await screen.findByRole("region", { name: "Book" });
  await user.click(
    within(book).getByRole("button", { name: /settings.*Chapter 1/iu }),
  );
  await user.type(
    screen.getByRole("textbox", { name: "Chapter title or original heading" }),
    "Ferry lights",
  );
  await user.keyboard("{Enter}");
  const heading = within(book).getByRole("heading", { name: "Ferry lights" });
  expect(heading.parentElement).toHaveTextContent("Unsaved");
  expect(screen.getByRole("button", { name: "Save layout" })).toBeEnabled();
  expect(read().revision).toBe(0);
});

it("saves from chapter settings and from unfocused Book contents", async () => {
  const read = fixture(2);
  const user = userEvent.setup();
  await renderWithProviders({ path: route });
  const book = await screen.findByRole("region", { name: "Book" });
  await user.click(
    within(book).getByRole("button", { name: /settings.*Chapter 1/iu }),
  );
  await user.type(
    screen.getByRole("textbox", { name: "Chapter title or original heading" }),
    "Ferry lights",
  );
  await user.keyboard("{Control>}s{/Control}");
  expect(await screen.findByText("Layout saved.")).toBeVisible();
  expect(read()).toMatchObject({
    revision: 1,
    marks: [{ title: "Ferry lights" }],
  });

  await user.click(
    within(book).getByRole("button", { name: /^Harbour scene 1$/u }),
  );
  await user.click(screen.getByRole("button", { name: "Leave out" }));
  await user.click(screen.getByRole("button", { name: "Discard changes" }));
  await user.click(
    within(await screen.findByRole("dialog")).getByRole("button", {
      name: "Discard changes",
    }),
  );
  await waitFor(() =>
    expect(within(book).getByRole("heading", { level: 1 })).toHaveFocus(),
  );
  expect(read().revision).toBe(1);

  await user.click(screen.getByRole("button", { name: "Leave out" }));
  (document.activeElement as HTMLElement).blur();
  expect(document.body).toHaveFocus();
  await user.keyboard("{Control>}s{/Control}");
  await waitFor(() => expect(read().revision).toBe(2));
});
