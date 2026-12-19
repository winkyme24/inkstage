import type { Api } from "../../api/client";
import type { components } from "../../api/schema";
import { sceneParams } from "./draft-data";

type Schema = components["schemas"];

export type SceneRunRequest = Omit<Schema["ContextRequest"], "format">;
export type SceneRun = Schema["RunDetail"];
export type SceneEditTool = "scene_revise" | "scene_continue";
export type SceneEditBase = {
  title: string;
  text: string;
  reference: { base_version_id: string } | { draft_revision: number };
};
export type SceneEdit = SceneEditBase & {
  tool: SceneEditTool;
  previousInstruction?: string;
  instructionDraftId?: string;
};

export function isSceneEdit(tool: string): tool is SceneEditTool {
  return tool === "scene_revise" || tool === "scene_continue";
}

export function runBaseVersion(run: SceneRun) {
  const context = run.manifest.scene_context;
  if (
    context &&
    typeof context === "object" &&
    "base_version_id" in context &&
    typeof context.base_version_id === "string"
  )
    return context.base_version_id;
  // Runs started before the manifest recorded the base still name a saved version.
  if (typeof run.input.base_version_id === "string")
    return run.input.base_version_id;
}

export type SendPreview = Schema["ContextPreview"];
export type SendSize = Schema["ContextSizePreview"];
export type SendScope = Schema["Size"];

const runs = "/api/projects/{project_id}/assist/runs";
const detail = "/api/projects/{project_id}/assist/runs/{run_id}";

export async function previewSceneRun(
  api: Api,
  projectId: string,
  sceneId: string,
  body: SceneRunRequest,
  signal?: AbortSignal,
) {
  return (
    await api.POST(
      "/api/projects/{project_id}/scenes/{scene_id}/context-preview",
      {
        params: { path: sceneParams(projectId, sceneId) },
        body: { format: "prose", ...body },
        signal,
      },
    )
  ).data!;
}

export async function readSceneRuns(
  api: Api,
  projectId: string,
  sceneId: string,
  query: {
    tool?: SceneRunRequest["tool"];
    session_id?: string;
    has_options?: boolean;
    limit?: number;
    offset?: number;
  },
  signal?: AbortSignal,
) {
  return (
    await api.GET(runs, {
      params: {
        path: { project_id: projectId },
        query: { ...query, scene_id: sceneId },
      },
      signal,
    })
  ).data!;
}

export async function readSceneRun(
  api: Api,
  projectId: string,
  runId: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET(detail, {
      params: { path: { project_id: projectId, run_id: runId } },
      signal,
    })
  ).data!;
}

export async function startSceneRun(
  api: Api,
  projectId: string,
  sceneId: string,
  request: SceneRunRequest,
  sessionId: string,
  previousRunId: string | null,
  contextDigest: string,
  confirmation?: string,
) {
  const { tool, ...input } = request;
  return (
    await api.POST(runs, {
      params: { path: { project_id: projectId } },
      body: {
        anchor: { scene_id: sceneId },
        tool,
        input: { format: "prose", ...input },
        session_id: sessionId,
        scene_submission: {
          previous_run_id: previousRunId,
          context_digest: contextDigest,
        },
        budget_confirmation: confirmation,
      },
    })
  ).data!;
}

export async function stopSceneRun(api: Api, projectId: string, runId: string) {
  return (
    await api.POST("/api/projects/{project_id}/assist/runs/{run_id}/cancel", {
      params: { path: { project_id: projectId, run_id: runId } },
    })
  ).data!;
}
