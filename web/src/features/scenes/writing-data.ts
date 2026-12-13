import type { Api } from "../../api/client";
import type { components } from "../../api/schema";
import type { Draft } from "../../shared/draft-store";

export type Writing = components["schemas"]["Writing"];
export type WritingFields = Omit<Writing, "revision" | "style_samples"> & {
  style_samples: NonNullable<Writing["style_samples"]>;
};
export const writingResource = "writing-settings";

export function writingFields(record: Writing): WritingFields {
  return {
    context_size: record.context_size,
    revealed_before: record.revealed_before,
    scene_budget_usd: record.scene_budget_usd,
    scene_length: record.scene_length,
    style_notes: record.style_notes,
    style_samples: record.style_samples ?? [],
  };
}

export async function loadWriting(
  api: Api,
  project_id: string,
  signal?: AbortSignal,
) {
  return (
    await api.GET("/api/projects/{project_id}/writing", {
      params: { path: { project_id } },
      signal,
    })
  ).data!;
}

export async function writeSettings(api: Api, draft: Draft, loaded?: Writing) {
  const project_id = draft.scope.projectId;
  const base =
    loaded?.revision === draft.revision
      ? loaded
      : await loadWriting(api, project_id);
  return (
    await api.PUT("/api/projects/{project_id}/writing", {
      params: { path: { project_id } },
      body: {
        ...writingFields(base),
        ...(draft.fields as Partial<WritingFields>),
        revision: draft.revision,
      },
    })
  ).data!;
}
