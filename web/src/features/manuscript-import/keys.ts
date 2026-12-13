import { keys } from "../../api/keys";

export const importKeys = {
  history: (project: string) =>
    keys.projectData(project, "manuscript-import", "history"),
};
