import type { ComponentType } from "react";

interface ShellRoute {
  path: string;
  Component: ComponentType;
}

const routes = new Map<string, ShellRoute>();

export function registerShellRoute(route: ShellRoute) {
  routes.set(route.path, route);
}

export function shellRoutes() {
  return [...routes.values()];
}
