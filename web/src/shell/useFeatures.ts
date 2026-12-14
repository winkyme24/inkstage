import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect } from "react";
import type { Api } from "../api/client";
import type { paths } from "../api/schema";
import { navigationEntries } from "./navigation";
import { shellRoutes } from "./routes";
import type { SessionUser } from "./session-types";

type FeatureStates =
  paths["/api/features"]["get"]["responses"][200]["content"]["application/json"];
const empty: Readonly<Partial<FeatureStates>> = Object.freeze({});
export const FeatureStatesContext = createContext(empty);

export function useFeatures() {
  return useContext(FeatureStatesContext);
}

export function useSessionFeatures(api: Api, user: SessionUser | null) {
  const registered =
    navigationEntries().some(({ feature }) => feature) ||
    shellRoutes().some(({ feature }) => feature);
  const userId = user?.id;
  const canDiscover = Boolean(
    user && !user.password_change_required && registered,
  );
  const cache = useQueryClient();
  const { data } = useQuery({
    queryKey: ["extension-features", userId],
    enabled: (query) => canDiscover && query.state.data === undefined,
    // The API already cancels on session change. Keeping the query alive
    // across screen changes gives every subscriber the same answer.
    queryFn: async () =>
      (await api.GET("/api/features", { cache: "no-store" })).data ?? empty,
    gcTime: Infinity,
    networkMode: "online",
    retry: 2,
    retryDelay: (attempt) => 250 * 2 ** attempt,
    retryOnMount: false,
    refetchOnReconnect: true,
    refetchOnWindowFocus: true,
  });

  useEffect(() => {
    if (!canDiscover || data !== undefined) return;
    // A window can regain focus without changing the tab's visibility.
    function onFocus() {
      void cache.refetchQueries(
        {
          queryKey: ["extension-features", userId],
          exact: true,
          type: "active",
          predicate: (query) => query.state.status === "error",
        },
        { cancelRefetch: false },
      );
    }
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [cache, canDiscover, data, userId]);

  return user && !user.password_change_required ? (data ?? empty) : empty;
}
