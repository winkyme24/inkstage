import { keys } from "../../api/keys";

export const sceneKeys = {
  all: (project: string) => keys.projectData(project, "scenes"),
  list: (project: string) => keys.projectData(project, "scenes", "list"),
  detail: (project: string, id: string) =>
    keys.projectData(project, "scenes", "detail", id),
  deleted: (project: string) => keys.projectData(project, "scenes", "deleted"),
  draft: (project: string, id: string) =>
    keys.projectData(project, "scenes", "draft", id),
  versions: (project: string, id: string) =>
    keys.projectData(project, "scenes", "versions", id),
  version: (project: string, id: string, version: string) =>
    keys.projectData(project, "scenes", "versions", id, version),
  assembly: (project: string, ids: readonly string[]) =>
    keys.projectData(project, "scenes", "assembly", ...ids),
  outline: (project: string) => keys.projectData(project, "scenes", "outline"),
  card: (project: string, id: string) =>
    keys.projectData(project, "scenes", "cards", id),
  cards: (project: string, kind: string, query: string, page: number) =>
    keys.projectData(project, "scenes", "cards", kind, query, page),
  writing: (project: string) => keys.projectData(project, "writing"),
};
