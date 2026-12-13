import type { ComponentType } from "react";
import { matchRoutes } from "react-router";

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

export function screenPattern(pathname: string) {
  return matchRoutes(shellRoutes(), pathname)?.[0]?.route.path ?? "*";
}
