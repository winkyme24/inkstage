import { keys } from "../../api/keys";
import type { components } from "../../api/schema";

export type IdeaFilters = {
  status: components["schemas"]["StatusFilter"];
  q: string;
  tag: string;
};

export const ideasKey = {
  view: (projectId: string) => keys.projectData(projectId, "idea-pool-view"),
  resource: (projectId: string) => keys.projectData(projectId, "ideas"),
  list: (projectId: string, filters: IdeaFilters, offset: number) =>
    keys.projectData(projectId, "ideas", "list", filters, offset),
  detail: (projectId: string, ideaId: string) =>
    keys.projectData(projectId, "ideas", "detail", ideaId),
  tags: (projectId: string) => keys.projectData(projectId, "ideas", "tags"),
  deleted: (projectId: string) => keys.projectData(projectId, "trash", "ideas"),
  trash: (projectId: string, offset: number) =>
    keys.projectData(projectId, "trash", "ideas", offset),
};
