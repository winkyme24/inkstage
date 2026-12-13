import type { Api } from "../../api/client";
import type { components } from "../../api/schema";
import type { Draft, DraftScope } from "../../shared/draft-store";

export type NodeDetail = components["schemas"]["NodeDetail"];
export type TreeNode = components["schemas"]["TreeNode"];
export type OutlineData = components["schemas"]["OutlineTree"];
export type Editable = Pick<
  NodeDetail,
  "title" | "body" | "purpose" | "state" | "pinned"
>;
export const editableFields = [
  "title",
  "body",
  "purpose",
  "state",
  "pinned",
] as const;
export const states = ["fixed", "rough", "open"] as const;
export const nodeResource = "outline-node";

export function nodeScope(
  accountId: string,
  projectId: string,
  resourceId: string,
): DraftScope {
  return { accountId, projectId, resourceId, resource: nodeResource };
}

export function pathFor(projectId: string, nodeId: string) {
  return { project_id: projectId, node_id: nodeId };
}

export async function loadNode(
  api: Api,
  project: string,
  node: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET("/api/projects/{project_id}/outline/nodes/{node_id}", {
      params: { path: pathFor(project, node) },
      signal,
    })
  ).data;
}

export async function patchNode(
  api: Api,
  draft: Draft<Editable>,
  revision = draft.revision,
) {
  const { data } = await api.PATCH(
    "/api/projects/{project_id}/outline/nodes/{node_id}",
    {
      params: { path: pathFor(draft.scope.projectId, draft.scope.resourceId) },
      body: { ...draft.fields, revision },
    },
  );
  if (
    !data ||
    data.id !== draft.scope.resourceId ||
    !Number.isInteger(data.revision)
  )
    throw new Error("The save response did not confirm the node revision.");
  return data;
}

export async function addNode(
  api: Api,
  project: string,
  values: Partial<Editable> & { title: string },
  unplaced = false,
) {
  const { data } = await api.POST("/api/projects/{project_id}/outline/nodes", {
    params: { path: { project_id: project } },
    body: {
      ...values,
      pinned: values.pinned ?? false,
      state: values.state ?? "rough",
      unplaced,
    },
  });
  if (!data || typeof data.id !== "string" || !Number.isInteger(data.revision))
    throw new Error("The create response did not confirm the node.");
  return data;
}

export function cleanText(value: string) {
  return Array.from(value)
    .filter(
      (char) => char.charCodeAt(0) >= 32 || ["\t", "\n", "\r"].includes(char),
    )
    .join("");
}
