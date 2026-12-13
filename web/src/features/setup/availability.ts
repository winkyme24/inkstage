import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useApi } from "../../shell/api-context";
import { canUseCredential } from "../keys/public";
import { setupKeys } from "./keys";

export function useModelsAvailable(userId: string | undefined) {
  const api = useApi();
  const cache = useQueryClient();
  return useQuery({
    enabled: Boolean(userId),
    queryKey: setupKeys.credentials(userId ?? ""),
    queryFn: async ({ signal }) => {
      const pageSize = 100;
      for (let offset = 0; ; offset += pageSize) {
        const { data } = await api.GET("/api/me/credentials", {
          params: { query: { offset, limit: pageSize } },
          signal,
        });
        if (data?.some((row) => canUseCredential(cache, userId ?? "", row)))
          return true;
        if (!data || data.length < pageSize) return false;
      }
    },
  });
}

export function useProjectsAvailable(userId: string | undefined) {
  const api = useApi();
  return useQuery({
    enabled: Boolean(userId),
    queryKey: setupKeys.projects(userId ?? ""),
    queryFn: async ({ signal }) => {
      const { data } = await api.GET("/api/projects", {
        params: { query: { limit: 1 } },
        signal,
      });
      return Boolean(data?.length);
    },
  });
}
