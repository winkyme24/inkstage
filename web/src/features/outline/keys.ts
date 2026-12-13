import { keys } from "../../api/keys";

export const outlineKeys = {
  all: (projectId: string) => keys.projectData(projectId, "outline"),
  tree: (projectId: string) => keys.projectData(projectId, "outline", "tree"),
  contents: (projectId: string) =>
    keys.projectData(projectId, "outline", "contents"),
  trash: (projectId: string) => keys.projectData(projectId, "trash", "outline"),
  trashPage: (projectId: string, page: number) =>
    keys.projectData(projectId, "trash", "outline", page),
  cards: (projectId: string, query: string, page: number) =>
    keys.projectData(projectId, "cards", "outline-picker", query, page),
  node: (projectId: string, nodeId: string) =>
    keys.projectData(projectId, "outline", "node", nodeId),
};
