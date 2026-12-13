import type { Api } from "../../api/client";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import type { Draft } from "../../shared/draft-store";
import type { SceneSummary } from "./scene-data";

export type ProseDraft = components["schemas"]["DraftResponse"];
export type ProseFields = { text: string; parent_ids: string[] };
export type SceneVersion = components["schemas"]["VersionSummary"];
export type VersionDetail = components["schemas"]["VersionDetail"];
export type AssemblyReport = components["schemas"]["AssemblyReport"];
type KeepVersion = components["schemas"]["DraftRevisionRequest"];
type VersionSource = components["schemas"]["DraftVersionSource"];
type Choice = components["schemas"]["VersionChoice"] | KeepVersion;

export const proseResource = "scene-prose";
export const proseLimit = 30_000;
export const proseFields = (record: ProseDraft): ProseFields => ({
  text: record.text,
  parent_ids: record.parent_ids ?? [],
});
export const sceneParams = (project_id: string, scene_id: string) => ({
  project_id,
  scene_id,
});

export async function loadProse(
  api: Api,
  project: string,
  id: string,
  signal?: AbortSignal,
  deleted?: boolean,
): Promise<ProseDraft> {
  return (
    await api.GET("/api/projects/{project_id}/scenes/{scene_id}/draft", {
      params: { path: sceneParams(project, id), query: { deleted } },
      signal,
    })
  ).data!;
}

export function draftText(snapshot: Draft): ProseFields {
  const { text, parent_ids } = snapshot.fields as Partial<ProseFields>;
  if (text === undefined) throw new Error("The prose snapshot has no text.");
  if (Array.from(text).length > proseLimit)
    throw new ApiError(422, "scene_prose_too_long", "");
  return { text, parent_ids: parent_ids ?? [] };
}

export async function writeProse(api: Api, draft: Draft): Promise<ProseDraft> {
  const { projectId, resourceId } = draft.scope;
  return (
    await api.PUT("/api/projects/{project_id}/scenes/{scene_id}/draft", {
      params: { path: sceneParams(projectId, resourceId) },
      body: { ...draftText(draft), revision: draft.revision },
    })
  ).data!;
}

export async function listVersions(
  api: Api,
  project: string,
  id: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET("/api/projects/{project_id}/scenes/{scene_id}/versions", {
      params: { path: sceneParams(project, id) },
      signal,
    })
  ).data!;
}

export async function loadVersion(
  api: Api,
  project: string,
  id: string,
  version_id: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET(
      "/api/projects/{project_id}/scenes/{scene_id}/versions/{version_id}",
      {
        params: { path: { ...sceneParams(project, id), version_id } },
        signal,
      },
    )
  ).data!;
}

export async function saveVersion(
  api: Api,
  project: string,
  id: string,
  body: KeepVersion | (KeepVersion & ProseFields),
) {
  return (
    await api.POST("/api/projects/{project_id}/scenes/{scene_id}/versions", {
      params: { path: sceneParams(project, id) },
      body,
    })
  ).data;
}

export async function replaceProse(
  api: Api,
  project: string,
  id: string,
  body:
    | VersionSource
    | (ProseFields & { revision: number; resolve_conflict: true }),
): Promise<ProseDraft> {
  return (
    await api.POST(
      "/api/projects/{project_id}/scenes/{scene_id}/draft/replace",
      {
        params: { path: sceneParams(project, id) },
        body,
      },
    )
  ).data!;
}

export async function setChoice(
  api: Api,
  project: string,
  id: string,
  body?: Choice,
) {
  const params = { path: sceneParams(project, id) };
  return (
    body
      ? await api.PUT("/api/projects/{project_id}/scenes/{scene_id}/chosen", {
          params,
          body,
        })
      : await api.DELETE(
          "/api/projects/{project_id}/scenes/{scene_id}/chosen",
          { params },
        )
  ).data!;
}

export async function saveVersionNote(
  api: Api,
  project: string,
  id: string,
  version: SceneVersion,
  note: string | null,
) {
  return (
    await api.PATCH(
      "/api/projects/{project_id}/scenes/{scene_id}/versions/{version_id}",
      {
        params: {
          path: { ...sceneParams(project, id), version_id: version.id },
        },
        body: { note, expected_note: version.note },
      },
    )
  ).data!;
}

export async function eraseVersion(
  api: Api,
  project: string,
  id: string,
  version_id: string,
) {
  await api.DELETE(
    "/api/projects/{project_id}/scenes/{scene_id}/versions/{version_id}",
    {
      params: { path: { ...sceneParams(project, id), version_id } },
    },
  );
}

export async function listDeletedScenes(
  api: Api,
  project_id: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET("/api/projects/{project_id}/scenes", {
      params: { path: { project_id }, query: { deleted: true } },
      signal,
    })
  ).data!;
}

export async function deleteScene(
  api: Api,
  project: string,
  scene: SceneSummary,
) {
  await api.DELETE("/api/projects/{project_id}/scenes/{scene_id}", {
    params: {
      path: sceneParams(project, scene.id),
      query: { revision: scene.revision },
    },
  });
}

export async function restoreScene(
  api: Api,
  project: string,
  scene: SceneSummary,
) {
  return (
    await api.POST("/api/projects/{project_id}/scenes/{scene_id}/restore", {
      params: { path: sceneParams(project, scene.id) },
      body: { revision: scene.revision },
    })
  ).data!;
}

export async function eraseScene(
  api: Api,
  project: string,
  scene: SceneSummary,
) {
  await api.POST("/api/projects/{project_id}/scenes/{scene_id}/erase", {
    params: { path: sceneParams(project, scene.id) },
    body: { revision: scene.revision },
  });
}

export async function loadAssembly(
  api: Api,
  project_id: string,
  ids: string[],
  signal?: AbortSignal,
) {
  return (
    await api.GET("/api/projects/{project_id}/scenes/assembly", {
      params: {
        path: { project_id },
        query: { scene_id: ids.length ? ids : undefined },
      },
      signal,
    })
  ).data!;
}
