import type { Api } from "../../api/client";
import type { components } from "../../api/schema";
import type {
  Draft,
  DraftFields,
  DraftScope,
  DraftStore,
} from "../../shared/draft-store";

export type Scene = components["schemas"]["SceneDetail"];
export type SceneSummary = components["schemas"]["SceneSummary"];
export type ScenePatch = components["schemas"]["ScenePatch"];
export type Placement = components["schemas"]["Placement"];
export type Card = components["schemas"]["EntityOutput"];
export type OutlineNode = components["schemas"]["TreeNode"];
export type PlanFields = {
  notes: string;
  reveals: string;
  pov_id: string | null;
  target_length: number | null;
  extra_card_ids: string[];
  cast: NonNullable<ScenePatch["cast"]>;
  place_id: string | null;
  outline_node_ids: string[];
};

export const sceneResource = "scene-plan";

export async function changeSceneRevision(
  store: DraftStore,
  account: string,
  project: string,
  id: string,
  revision: number,
  change: () => Promise<Scene>,
) {
  const scope = scopeFor(account, project, sceneResource, id);
  await store.waitForSave(scope);
  return store.changeRevision(scope, revision, change);
}
export const scenePath = (project: string, id?: string) =>
  id ? `/p/${project}/scenes/${id}` : `/p/${project}/scenes`;

export function scopeFor(
  accountId: string,
  projectId: string,
  resource: string,
  resourceId: string,
): DraftScope {
  return { accountId, projectId, resource, resourceId };
}

export function planFields(scene: Scene): PlanFields {
  return {
    notes: scene.brief.notes,
    reveals: scene.brief.reveals,
    pov_id: scene.brief.pov_id ?? null,
    target_length: scene.brief.target_length ?? null,
    extra_card_ids: scene.brief.extra_card_ids ?? [],
    cast: scene.cast,
    place_id: scene.place_id,
    outline_node_ids: scene.outline_node_ids ?? [],
  };
}

const pathFor = (project_id: string, scene_id: string) => ({
  project_id,
  scene_id,
});

export async function loadScenes(
  api: Api,
  project_id: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET("/api/projects/{project_id}/scenes", {
      params: { path: { project_id } },
      signal,
    })
  ).data!;
}

export async function loadScene(
  api: Api,
  project: string,
  id: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET("/api/projects/{project_id}/scenes/{scene_id}", {
      params: { path: pathFor(project, id) },
      signal,
    })
  ).data!;
}

export async function patchScene(
  api: Api,
  project: string,
  id: string,
  body: ScenePatch,
) {
  return (
    await api.PATCH("/api/projects/{project_id}/scenes/{scene_id}", {
      params: { path: pathFor(project, id) },
      body,
    })
  ).data!;
}

export async function writeSceneDraft(
  api: Api,
  draft: Draft<DraftFields>,
  loaded?: Scene,
) {
  const { projectId, resourceId } = draft.scope;
  const { cast, place_id, outline_node_ids, ...brief } =
    draft.fields as Partial<PlanFields>;
  const body: ScenePatch = {
    cast,
    place_id,
    outline_node_ids,
    revision: draft.revision,
  };
  if (Object.keys(brief).length) {
    const base =
      loaded?.revision === draft.revision
        ? loaded
        : await loadScene(api, projectId, resourceId);
    body.brief = { ...base.brief, ...brief };
  }
  return patchScene(api, projectId, resourceId, body);
}

export async function moveScene(
  api: Api,
  project: string,
  scene: SceneSummary,
  placement: Placement,
) {
  return (
    await api.POST("/api/projects/{project_id}/scenes/{scene_id}/move", {
      params: { path: pathFor(project, scene.id) },
      body: { ...placement, revision: scene.revision },
    })
  ).data!;
}

export async function loadOutline(
  api: Api,
  project_id: string,
  signal?: AbortSignal,
) {
  const { data } = await api.GET("/api/projects/{project_id}/outline/nodes", {
    params: { path: { project_id } },
    signal,
  });
  const nodes: { id: string; title: string; depth: number }[] = [];
  function append(items: OutlineNode[], depth: number) {
    for (const node of items) {
      nodes.push({ id: node.id, title: node.title, depth });
      append(node.children, depth + 1);
    }
  }
  if (data && !Array.isArray(data)) {
    append(data.tree, 0);
    append(data.unplaced, 0);
  }
  return nodes;
}
