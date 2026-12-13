import { keys } from "../../api/keys";

export const sceneKeys = {
  list: (project: string) => keys.projectData(project, "scenes", "list"),
  detail: (project: string, id: string) =>
    keys.projectData(project, "scenes", "detail", id),
  outline: (project: string) => keys.projectData(project, "scenes", "outline"),
  card: (project: string, id: string) =>
    keys.projectData(project, "scenes", "cards", id),
  cards: (project: string, kind: string, query: string, page: number) =>
    keys.projectData(project, "scenes", "cards", kind, query, page),
  writing: (project: string) => keys.projectData(project, "writing"),
};
