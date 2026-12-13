import { keys } from "../../api/keys";

export const projectListKeys = {
  account: keys.account,
  all: keys.projects,
  page: (deleted: boolean, page: number) =>
    [...keys.projects, deleted ? "trash" : "active", page] as const,
  project: keys.project,
};
