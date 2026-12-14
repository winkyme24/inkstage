import { useQuery } from "@tanstack/react-query";
import { useContext } from "react";
import type { paths } from "../api/schema";
import { useApi } from "./api-context";
import { navigationEntries } from "./navigation";
import { shellRoutes } from "./routes";
import { UserContext } from "./user-context";

type FeatureStates =
  paths["/api/features"]["get"]["responses"][200]["content"]["application/json"];
const empty: Readonly<Partial<FeatureStates>> = Object.freeze({});

export function useFeatures(): Readonly<Partial<FeatureStates>> {
  const api = useApi();
  const user = useContext(UserContext);
  const registered =
    navigationEntries().some(({ feature }) => feature) ||
    shellRoutes().some(({ feature }) => feature);
  const { data } = useQuery({
    queryKey: ["extension-features", user?.id],
    enabled: Boolean(user && !user.must_change_password && registered),
    // The API already cancels on session change. Keeping the query alive
    // across screen changes gives every subscriber the same answer.
    queryFn: async () =>
      (await api.GET("/api/features", { cache: "no-store" })).data ?? empty,
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
    retryOnMount: false,
    refetchOnReconnect: false,
    refetchOnWindowFocus: false,
  });
  return user && !user.must_change_password ? (data ?? empty) : empty;
}
