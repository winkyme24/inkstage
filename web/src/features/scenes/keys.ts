import { keys } from "../../api/keys";

export const sceneKeys = {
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
  runs: (project: string, id: string) =>
    keys.projectData(project, "scenes", "runs", id),
  run: (project: string, id: string, run: string) =>
    keys.projectData(project, "scenes", "runs", id, "detail", run),
  preview: (project: string, id: string, revision: number) =>
    keys.projectData(project, "scenes", "preview", id, revision),
  assembly: (project: string, ids: readonly string[]) =>
    keys.projectData(project, "scenes", "assembly", ...ids),
  outline: (project: string) => keys.projectData(project, "scenes", "outline"),
  card: (project: string, id: string) =>
    keys.projectData(project, "scenes", "cards", id),
  cards: (project: string, kind: string, query: string, page: number) =>
    keys.projectData(project, "scenes", "cards", kind, query, page),
  writing: (project: string) => keys.projectData(project, "writing"),
};
