import { keys } from "../../api/keys";

export const cardKeys = {
  all: (project: string) => keys.projectData(project, "cards"),
  list: (project: string, kind: string, search: string, page: number) =>
    keys.projectData(project, "cards", "list", kind, search, page),
  detail: (project: string, card: string) =>
    keys.projectData(project, "cards", "detail", card),
  history: (project: string, card: string, page: number) =>
    keys.projectData(project, "cards", "history", card, page),
  revision: (project: string, card: string, revision: number) =>
    keys.projectData(project, "cards", "revision", card, revision),
  picker: (
    project: string,
    kinds: readonly string[],
    search: string,
    page: number,
  ) => keys.projectData(project, "cards", "picker", kinds, search, page),
  trash: (project: string) => keys.projectData(project, "trash", "cards"),
  deleted: (project: string, page: number) =>
    keys.projectData(project, "trash", "cards", page),
};
