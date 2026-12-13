import { keys } from "../../api/keys";
import type { ExportRange, OutputFormat } from "./book-data";

export const bookKeys = {
  formats: [...keys.account, "outputs"] as const,
  all: (projectId: string) => keys.projectData(projectId, "outputs", "novel"),
  layout: (projectId: string) =>
    [...bookKeys.all(projectId), "layout"] as const,
  report: (projectId: string) =>
    [...bookKeys.all(projectId), "report"] as const,
  exportReport: (
    projectId: string,
    range: ExportRange,
    format?: OutputFormat,
  ) => [...bookKeys.report(projectId), range, format] as const,
  scenes: (projectId: string, deleted = false) =>
    [...bookKeys.all(projectId), "scenes", deleted] as const,
};
