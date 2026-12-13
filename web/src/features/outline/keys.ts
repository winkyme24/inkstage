import { keys } from "../../api/keys";

export const outlineKeys = {
  all: (projectId: string) => keys.projectData(projectId, "outline"),
  tree: (projectId: string) => keys.projectData(projectId, "outline", "tree"),
  node: (projectId: string, nodeId: string) =>
    keys.projectData(projectId, "outline", "node", nodeId),
};
