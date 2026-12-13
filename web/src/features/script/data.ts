import type { Api } from "../../api/client";
import { ApiError } from "../../api/errors";
import { keys } from "../../api/keys";
import type { components } from "../../api/schema";
import { layoutPath } from "../book/public";
import type { Draft, DraftFields } from "../../shared/draft-store";

type Schema = components["schemas"];
export type Scene = Schema["SceneSummary"];
export type Adaptation = Schema["ScreenplayState"];
export type Settings = Schema["ScreenplayLayoutSettings"];
export type Mark = Schema["LayoutMark"];
export type Run = Schema["RunDetail"];
export type RunPreview = Schema["ScreenplayPreview"];
export type Tier = Schema["Tier"];
export type Layout = Omit<Schema["LayoutResponse"], "settings"> & {
  settings: Settings;
};
export const resource = "screenplay-layout";
export const scriptKeys = {
  scope: (project: string) => keys.projectData(project, "script"),
  scenes: (project: string) => keys.projectData(project, "script", "scenes"),
  deletedScenes: (project: string) =>
    keys.projectData(project, "script", "deleted-scenes"),
  scene: (project: string, scene: string) =>
    keys.projectData(project, "script", "scene", scene),
  version: (
    project: string,
    scene: string,
    version: string,
    format: "prose" | "screenplay" = "prose",
  ) => keys.projectData(project, "script", "version", scene, version, format),
  layout: (project: string) => keys.projectData(project, "script", "layout"),
  report: (project: string) => keys.projectData(project, "script", "report"),
  adaptation: (project: string, id: string) =>
    keys.projectData(project, "script", "adaptation", id),
  runs: (project: string, session?: string) =>
    keys.projectData(project, "script", "runs", session ?? "latest"),
  history: (project: string) =>
    keys.projectData(project, "script", "run-history"),
  run: (project: string, id: string) =>
    keys.projectData(project, "script", "run", id),
  preview: (project: string, ids: readonly string[]) =>
    keys.projectData(project, "script", "preview", ...ids),
};

const layoutUrl = "/api/projects/{project_id}/outputs/{form}/layout";
const adaptationUrl =
  "/api/projects/{project_id}/scenes/{scene_id}/adaptations/{form}";
const runsUrl = "/api/projects/{project_id}/assist/runs";
const anchor = (project_id: string, scene_id: string) => ({
  project_id,
  scene_id,
  form: "screenplay" as const,
});

export async function loadLayout(
  api: Api,
  project: string,
  signal?: AbortSignal,
): Promise<Layout> {
  const { data } = await api.GET(layoutUrl, {
    params: { path: layoutPath(project, "screenplay") },
    signal,
  });
  if (!data || data.settings.form !== "screenplay")
    throw new ApiError(0, "unexpected", "");
  return { ...data, settings: data.settings };
}

export const fields = [
  "title",
  "author",
  "screenplay_kind",
  "allow_voice_over",
  "adaptation_notes",
  "scene_numbering",
  "text_encoding",
  "missing_text",
] as const;
export const markKey = (id: string) => `mark:${id}`;
export function layoutFields(layout: Layout): DraftFields {
  return {
    ...Object.fromEntries(
      fields.map((key) => [key, layout.settings[key] ?? null]),
    ),
    ...Object.fromEntries(
      layout.marks.map((mark) => [
        markKey(mark.scene_id),
        JSON.stringify(mark),
      ]),
    ),
  };
}

export function mergeLayout(
  layout: Layout,
  changed: Partial<DraftFields>,
): Layout {
  const settings = {
    ...layout.settings,
    ...Object.fromEntries(
      fields.filter((key) => key in changed).map((key) => [key, changed[key]]),
    ),
  };
  const marks = new Map(layout.marks.map((mark) => [mark.scene_id, mark]));
  for (const [key, value] of Object.entries(changed)) {
    if (!key.startsWith("mark:")) continue;
    if (typeof value === "string")
      marks.set(key.slice(5), JSON.parse(value) as Mark);
    else marks.delete(key.slice(5));
  }
  return { ...layout, settings, marks: [...marks.values()] };
}

export async function writeLayout(
  api: Api,
  draft: Draft,
  current?: Layout,
): Promise<Layout> {
  const project = draft.scope.projectId;
  const base = current ?? (await loadLayout(api, project));
  if (!current && base.revision !== draft.revision)
    throw new ApiError(409, "revision_conflict", "");
  const { settings, marks, revision } = mergeLayout(base, draft.fields);
  const { data } = await api.PUT(layoutUrl, {
    params: { path: layoutPath(project, "screenplay") },
    body: { settings, marks, revision },
  });
  if (!data || data.settings.form !== "screenplay")
    throw new ApiError(0, "unexpected", "");
  return { ...data, settings: data.settings };
}

export async function loadAdaptation(
  api: Api,
  project: string,
  scene: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET(adaptationUrl, {
      params: { path: anchor(project, scene) },
      signal,
    })
  ).data!;
}

export async function checkAdaptation(
  api: Api,
  project: string,
  scene: string,
  adaptation: Adaptation,
) {
  const { chosen_version_id, prose_version_id } = adaptation;
  if (!chosen_version_id || !prose_version_id) return;
  await api.POST(
    "/api/projects/{project_id}/scenes/{scene_id}/adaptations/{form}/checked",
    {
      params: { path: anchor(project, scene) },
      body: { screenplay_version_id: chosen_version_id, prose_version_id },
    },
  );
}

export async function previewRun(
  api: Api,
  project_id: string,
  scene_ids: string[],
  tier: Tier,
  signal?: AbortSignal,
) {
  return (
    await api.POST(
      "/api/projects/{project_id}/assist/runs/screenplay-preview",
      {
        params: { path: { project_id } },
        body: { scene_ids, tier },
        signal,
      },
    )
  ).data!;
}

export async function latestRun(
  api: Api,
  project_id: string,
  session_id?: string,
  signal?: AbortSignal,
) {
  return (
    (
      await listScriptRuns(api, project_id, { session_id, limit: 1 }, signal)
    )[0] ?? null
  );
}

export async function listScriptRuns(
  api: Api,
  project_id: string,
  {
    session_id,
    limit = 20,
    offset,
  }: { session_id?: string; limit?: number; offset?: number },
  signal?: AbortSignal,
) {
  const { data } = await api.GET(runsUrl, {
    params: {
      path: { project_id },
      query: { tool: "screenplay_adapt", session_id, limit, offset },
    },
    signal,
  });
  return data ?? [];
}

export async function startRun(
  api: Api,
  project_id: string,
  scene_ids: string[],
  session_id: string,
  previous_run_id: string | null,
  context_digest: string,
  tier: Tier,
  question?: { token: string; skipBudget: boolean; skipNoRoom: boolean },
) {
  return (
    await api.POST(runsUrl, {
      params: { path: { project_id } },
      body: {
        tool: "screenplay_adapt",
        anchor: { scene_ids },
        session_id,
        scene_submission: { previous_run_id, context_digest },
        options: {
          screenplay_tier: tier,
          auto_context: true,
          second_review: false,
        },
        budget_confirmation: question?.token,
        skip_over_budget: question?.skipBudget,
        skip_no_room: question?.skipNoRoom,
      },
    })
  ).data!;
}
