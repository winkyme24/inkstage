import type { ComponentType } from "react";

export interface NavigationEntry {
  id: string;
  area: "project" | "account";
  route: string;
  labelKey: string;
  order: number;
  feature?: string;
}

const registry = new Map<string, NavigationEntry>();

export function registerNavigation(entry: NavigationEntry) {
  registry.set(entry.id, entry);
}

export function navigationEntries() {
  return [...registry.values()].sort(
    (first, second) => first.order - second.order,
  );
}

interface ProjectHeaderAction {
  id: string;
  order: number;
  Component: ComponentType;
}

const projectActions = new Map<string, ProjectHeaderAction>();

export function registerProjectHeaderAction(action: ProjectHeaderAction) {
  projectActions.set(action.id, action);
}

export function projectHeaderActions() {
  return [...projectActions.values()].sort(
    (first, second) => first.order - second.order,
  );
}
