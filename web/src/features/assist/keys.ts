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
