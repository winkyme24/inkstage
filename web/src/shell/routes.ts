import type { ComponentType } from "react";
import { matchRoutes } from "react-router";
import type { User } from "./session-types";
import type { SetupToken } from "./setup-token";

interface ShellRoute {
  path: string;
  Component: ComponentType;
  feature?: string;
}

const routes = new Map<string, ShellRoute>();
type HeaderProps = { projectId?: string };
const headerStatuses = new Map<string, ComponentType<HeaderProps>>();

export interface SetupScreenProps {
  user: User | null;
  token: SetupToken;
  accountReady: (user: User) => Promise<void>;
  returnToSignIn: () => Promise<void>;
  dismissOffer: () => void;
}

let setup:
  | {
      path: "/setup";
      Screen: ComponentType<SetupScreenProps>;
      Offer: ComponentType<{ dismiss: () => void }>;
      AccountHint: ComponentType<{ fallback: string }>;
    }
  | undefined;

export function registerSetupRoute(route: NonNullable<typeof setup>) {
  setup = route;
}

export function setupRoute() {
  return setup;
}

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
