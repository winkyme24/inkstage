import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { components } from "../../api/schema";
import { useApi } from "../../shell/api-context";
import { isActiveRun, useRunPoller } from "../../shared/useRunPoller";
import { runKeys } from "./keys";

export type Run =
  components["schemas"]["RunOutput"] | components["schemas"]["RunDetail"];
export type RunEntry = components["schemas"]["RunListEntry"];
export type Tool = components["schemas"]["ToolOutput"];
export type Item = components["schemas"]["ItemOutput"];
export type RunCreate = components["schemas"]["RunCreate"];

export function runPath(projectId: string, runId: string) {
  return { project_id: projectId, run_id: runId };
}

export function useRun(projectId: string, id?: string | null, enabled = true) {
  const api = useApi();
  const cache = useQueryClient();
  const active = useRunPoller<Run>({
    queryKey: runKeys.detail(projectId, id ?? ""),
    enabled: Boolean(id) && enabled,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(
        "/api/projects/{project_id}/assist/runs/{run_id}",
        {
          params: { path: runPath(projectId, id ?? "") },
          signal,
        },
      );
      if (!data) throw new Error("Missing run response");
      return data;
    },
  });
  const run = active.data;
  useEffect(() => {
    if (!enabled || !run || isActiveRun(run)) return;
    for (const status of ["queued", "running"] as const) {
      cache.setQueryData<RunEntry[]>(
        runKeys.active(projectId, status),
        (previous) => previous?.filter((item) => item.id !== run.id),
      );
    }
    void cache.invalidateQueries({
      queryKey: runKeys.history(projectId).slice(0, 3),
    });
  }, [cache, enabled, projectId, run]);
  return active;
}

function useActiveList(projectId: string, status: "queued" | "running") {
  const api = useApi();
  return useQuery({
    queryKey: runKeys.active(projectId, status),
    enabled: Boolean(projectId),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/assist/runs", {
          params: { path: { project_id: projectId }, query: { status } },
          signal,
        })
      ).data ?? [],
  });
}

export function useActiveRuns(projectId: string) {
  const queued = useActiveList(projectId, "queued");
  const running = useActiveList(projectId, "running");
  return {
    data: [
      ...new Map(
        [...(queued.data ?? []), ...(running.data ?? [])].map((run) => [
          run.id,
          run,
        ]),
      ).values(),
    ],
    confirmed:
      queued.isSuccess &&
      running.isSuccess &&
      !queued.isFetching &&
      !running.isFetching,
  };
}

export function useToolCatalogue(enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: runKeys.tools,
    enabled,
    queryFn: async ({ signal }) =>
      (await api.GET("/api/assist/tools", { signal })).data ?? [],
  });
}
