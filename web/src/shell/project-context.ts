import { createContext, useContext } from "react";
import type { components } from "../api/schema";

export type Project = components["schemas"]["ProjectOutput"];

export const ProjectContext = createContext<Project | null>(null);

export function useProject() {
  const project = useContext(ProjectContext);
  if (!project) throw new Error("A project route is required.");
  return project;
}
