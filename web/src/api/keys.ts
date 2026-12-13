export const keys = {
  account: ["account"] as const,
  projects: ["projects"] as const,
  projectScope: (projectId: string) => [projectId] as const,
  project: (projectId: string) => [projectId, "project"] as const,
  projectData: (projectId: string, ...parts: readonly unknown[]) =>
    [projectId, ...parts] as const,
};
