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
