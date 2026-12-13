import { keys } from "../../api/keys";

export const transferKeys = {
  outline: (projectId: string) =>
    keys.projectData(projectId, "outline", "transfer"),
};
