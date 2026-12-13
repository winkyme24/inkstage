import type { ComponentType } from "react";
import { matchRoutes } from "react-router";

interface ShellRoute {
  path: string;
  Component: ComponentType;
}

const routes = new Map<string, ShellRoute>();
type HeaderProps = { projectId?: string };
const headerStatuses = new Map<string, ComponentType<HeaderProps>>();

export function registerShellRoute(route: ShellRoute) {
  routes.set(route.path, route);
}

export function shellRoutes() {
  return [...routes.values()];
}

export function registerHeaderStatus(
  id: string,
  component: ComponentType<HeaderProps>,
) {
  headerStatuses.set(id, component);
}

export function shellHeaderStatuses() {
  return [...headerStatuses.entries()];
}

export function screenPattern(pathname: string) {
  return matchRoutes(shellRoutes(), pathname)?.[0]?.route.path ?? "*";
}
