import { useQuery } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import type { Api } from "../api/client";
import type { paths } from "../api/schema";
import { navigationEntries } from "./navigation";
import { shellRoutes } from "./routes";
import type { User } from "./session-types";

type FeatureStates =
  paths["/api/features"]["get"]["responses"][200]["content"]["application/json"];
const empty: Readonly<Partial<FeatureStates>> = Object.freeze({});
export const FeatureStatesContext = createContext(empty);

export function useFeatures() {
  return useContext(FeatureStatesContext);
}

export function useSessionFeatures(api: Api, user: User | null) {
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
