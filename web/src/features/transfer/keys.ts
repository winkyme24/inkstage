import { keys } from "../../api/keys";
import type { components } from "../../api/schema";

export const transferKeys = {
  outline: (projectId: string) =>
    keys.projectData(projectId, "outline", "transfer"),
  cards: (
    projectId: string,
    kind: components["schemas"]["EntityKind"] | undefined,
    query: string,
    offset: number,
  ) => keys.projectData(projectId, "cards", "transfer", kind, query, offset),
};
