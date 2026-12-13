import { keys } from "../../api/keys";

export const settingsKeys = {
  document: (projectId: string) =>
    keys.projectData(projectId, "project", "settings"),
  rules: (projectId: string) => keys.projectData(projectId, "rules"),
  list: (projectId: string, offset: number) =>
    keys.projectData(projectId, "rules", "list", offset),
  detail: (projectId: string, ruleId: string) =>
    keys.projectData(projectId, "rules", "detail", ruleId),
  deleted: (projectId: string) => keys.projectData(projectId, "trash", "rules"),
  trash: (projectId: string, offset: number) =>
    keys.projectData(projectId, "trash", "rules", offset),
};
