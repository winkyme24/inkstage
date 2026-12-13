import { keys } from "../../api/keys";

export const runKeys = {
  all: (projectId: string) => keys.projectData(projectId, "runs"),
  history: (projectId: string, offset = 0) =>
    keys.projectData(projectId, "runs", "history", offset),
  active: (projectId: string, status: "queued" | "running") =>
    keys.projectData(projectId, "runs", "active", status),
  detail: (projectId: string, runId: string) =>
    keys.projectData(projectId, "runs", "detail", runId),
  tools: ["assist-tools"] as const,
};

export const adoptionKeys = {
  all: (projectId: string) => keys.projectData(projectId, "adoptions"),
  history: (projectId: string, offset: number) =>
    keys.projectData(projectId, "adoptions", "history", offset),
  active: (projectId: string, itemId: string) =>
    keys.projectData(projectId, "adoptions", "active", itemId),
  detail: (projectId: string, adoptionId: string) =>
    keys.projectData(projectId, "adoptions", "detail", adoptionId),
};

export const assistCardKeys = {
  all: (projectId: string) => keys.projectData(projectId, "cards"),
  detail: (projectId: string, cardId: string) =>
    keys.projectData(projectId, "cards", "assist-detail", cardId),
  search: (projectId: string, search: string, page: number) =>
    keys.projectData(projectId, "cards", "assist-picker", search, page),
  matches: (
    projectId: string,
    kind: string | undefined,
    names: string[],
    refusedIds: string[],
  ) =>
    keys.projectData(
      projectId,
      "cards",
      "assist-figure",
      kind,
      names,
      refusedIds,
    ),
};
