import { useQuery } from "@tanstack/react-query";
import { useApi } from "../../shell/api-context";
import { setupKeys } from "./keys";

export function useModelsAvailable(userId: string | undefined) {
  const api = useApi();
  return useQuery({
    enabled: Boolean(userId),
    queryKey: setupKeys.credentials(userId ?? ""),
    queryFn: async ({ signal }) => {
      const { data } = await api.GET("/api/me/credentials", {
        params: { query: { limit: 1 } },
        signal,
      });
      return Boolean(data?.length);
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
