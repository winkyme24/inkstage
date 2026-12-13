import { keys } from "../../api/keys";

export const importKeys = {
  deleted: (project: string) =>
    keys.projectData(project, "manuscript-import", "deleted-scenes"),
  history: (project: string) =>
    keys.projectData(project, "manuscript-import", "history"),
};
