import type { Api } from "../../api/client";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import type { Draft, DraftFields, DraftValue } from "../../shared/draft-store";

type Schema = components["schemas"];
export type Layout = Omit<Schema["LayoutResponse"], "settings"> & {
  settings: Schema["NovelLayoutSettings"];
};
export type Settings = Layout["settings"];
export type Mark = Schema["LayoutMark"];
export type BookReport = Required<Schema["OutputReport"]>;
export type BookScene = Schema["SceneSummary"];
export type OutputFormat = Schema["FileFormat"];
export type Chapter = Schema["ContentsChapter"];
export type PreviewChapter = Chapter & { unsaved?: boolean };
export type ExportRange = { first_scene?: string; last_scene?: string };
export const layoutResource = "book-layout";
export type EditedSetting = Exclude<
  keyof Settings,
  "form" | "schema_version" | "imported_front_matter"
>;

export const layoutPath = (
  projectId: string,
  form: Schema["OutputForm"] = "novel",
) => ({
  project_id: projectId,
  form,
});
export const markKey = (id: string) => `mark:${id}`;
export const settingKey = (field: EditedSetting) => `setting:${field}`;
export const settingsFields = [
  "title",
  "author",
  "synopsis",
  "note",
  "numerals",
  "starting_number",
  "missing_text",
  "text_encoding",
  "chapter_word",
  "volume_word",
  "scene_break",
  "paragraph_indent",
  "empty_line_between_paragraphs",
  "word_chapter_page_break",
] as const satisfies readonly EditedSetting[];

export function trackLayout(layout: Layout): DraftFields {
  return Object.fromEntries([
    ...settingsFields.map((key) => [
      settingKey(key),
      layout.settings[key] ?? null,
    ]),
    ...layout.marks.map((mark) => [markKey(mark.scene_id), mark]),
  ]);
}

export function editLayout(
  layout: Layout,
  fields: Partial<DraftFields>,
  revision = layout.revision,
): Layout {
  const settings = { ...layout.settings };
  const marks = new Map(layout.marks.map((mark) => [mark.scene_id, mark]));
  for (const [key, value] of Object.entries(fields)) {
    if (key.startsWith("mark:")) {
      const id = key.slice(5);
      if (value === null) marks.delete(id);
      else if (value && typeof value === "object" && !Array.isArray(value))
        marks.set(id, { ...(value as Mark), scene_id: id });
    } else if (key.startsWith("setting:")) {
      const name = key.slice(8) as EditedSetting;
      if (settingsFields.includes(name) && value !== undefined)
        Object.assign(settings, { [name]: value });
    }
  }
  return { ...layout, settings, revision, marks: [...marks.values()] };
}

export function previewContents(
  saved: Chapter[],
  scenes: BookScene[],
  marks: ReadonlyMap<string, Mark>,
  edited: ReadonlySet<string>,
): PreviewChapter[] {
  if (!edited.size) return saved;
  const savedChapters = new Map(
    saved.map((chapter) => [chapter.scene_id, chapter]),
  );
  const result: PreviewChapter[] = [];
  let volume: { id: string; heading: string } | undefined;
  let chapter: PreviewChapter | undefined;
  for (const scene of scenes) {
    const mark = marks.get(scene.id);
    if (scene.narrative_pos === null || mark?.left_out) continue;
    const prior = savedChapters.get(scene.id);
    const changed = edited.has(scene.id);
    if (mark?.start === "volume") {
      volume = {
        id: scene.id,
        heading: changed
          ? (mark.volume_heading ?? mark.volume_title ?? scene.title)
          : (prior?.volume_heading ?? scene.title),
      };
    }
    if (
      !chapter ||
      mark?.start === "chapter" ||
      mark?.start === "volume" ||
      !mark?.start
    ) {
      chapter = {
        scene_id: scene.id,
        heading: changed
          ? (mark?.heading ?? mark?.title ?? scene.title)
          : (prior?.heading ?? scene.title),
        volume_id: volume?.id ?? null,
        volume_heading: volume?.heading ?? null,
        scenes: [],
        unsaved: changed || !prior || prior.volume_id !== (volume?.id ?? null),
      };
      result.push(chapter);
    }
    chapter.scenes.push(scene.id);
  }
  for (const chapter of result) {
    const before = savedChapters.get(chapter.scene_id)?.scenes;
    if (
      before?.length !== chapter.scenes.length ||
      chapter.scenes.some((id, i) => id !== before?.[i])
    )
      chapter.unsaved = true;
  }
  return result;
}

export async function loadLayout(
  api: Api,
  projectId: string,
  signal?: AbortSignal,
): Promise<Layout> {
  const { data } = await api.GET(
    "/api/projects/{project_id}/outputs/{form}/layout",
    {
      params: { path: layoutPath(projectId) },
      signal,
    },
  );
  if (!data || data.settings.form !== "novel")
    throw new Error("Missing novel layout");
  return { ...data, settings: data.settings };
}

export async function writeLayout(
  api: Api,
  projectId: string,
  draft: Draft,
  conflict?: Layout,
): Promise<Layout> {
  const current = conflict ?? (await loadLayout(api, projectId));
  if (!conflict && current.revision !== draft.revision)
    throw new ApiError(409, "revision_conflict", "");
  const { settings, marks, revision } = editLayout(current, draft.fields);
  const { data } = await api.PUT(
    "/api/projects/{project_id}/outputs/{form}/layout",
    {
      params: { path: layoutPath(projectId) },
      body: { settings, marks, revision },
    },
  );
  if (!data || data.settings.form !== "novel")
    throw new ApiError(0, "unexpected", "");
  return { ...data, settings: data.settings };
}

export async function loadBookScenes(
  api: Api,
  projectId: string,
  deleted: boolean,
  signal?: AbortSignal,
) {
  return (
    (
      await api.GET("/api/projects/{project_id}/scenes", {
        params: { path: { project_id: projectId }, query: { deleted } },
        signal,
      })
    ).data ?? []
  );
}

export async function loadBookReport(
  api: Api,
  projectId: string,
  signal?: AbortSignal,
  options?: ExportRange & { format?: OutputFormat },
  form: Schema["OutputForm"] = "novel",
) {
  const { data } = await api.GET(
    "/api/projects/{project_id}/outputs/{form}/report",
    {
      params: {
        path: layoutPath(projectId, form),
        query: { include_contents: form === "novel", ...options },
      },
      signal,
    },
  );
  if (!data) throw new Error("Missing output report");
  return {
    not_chosen: [],
    unplaced: [],
    draft_differs: [],
    unfinished: [],
    left_out: [],
    stranded_marks: [],
    empty_volumes: [],
    empty_chapters: [],
    heading_numbers: [],
    punctuation: [],
    removed_characters: [],
    chapters: [],
    contents: [],
    not_adapted: [],
    prose_changed: [],
    unselected_adaptations: [],
    doubtful_lines: [],
    layout_revision: null,
    ...data,
    missing_text: data.missing_text ?? "placeholder",
  } satisfies BookReport;
}

export function knownValue(value: DraftValue | undefined): string {
  return typeof value === "string" || typeof value === "number"
    ? String(value)
    : "";
}

export async function downloadBook(
  api: Api,
  projectId: string,
  format: OutputFormat,
  range: ExportRange & { split?: boolean },
  form: Schema["OutputForm"] = "novel",
) {
  const { data, response } = await api.GET(
    "/api/projects/{project_id}/outputs/{form}/export",
    {
      params: {
        path: layoutPath(projectId, form),
        query: { format, ...range },
      },
      parseAs: "blob",
    },
  );
  if (!data) throw new Error("Missing book download");
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encoded = /filename\*=UTF-8''([^;]+)/iu.exec(disposition)?.[1];
  const filename = encoded
    ? decodeURIComponent(encoded)
    : (/filename="([^"]+)"/iu.exec(disposition)?.[1] ?? "book");
  const url = URL.createObjectURL(data);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
