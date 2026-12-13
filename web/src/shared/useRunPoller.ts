import { useEffect, useRef, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import type { QueryFunction, QueryKey } from "@tanstack/react-query";

type Progress = { status: string; created_at: string };

export function isActiveRun(run?: Progress) {
  return run?.status === "queued" || run?.status === "running";
}

export function runPollInterval(
  run: Progress | undefined,
  hidden: boolean,
  now = Date.now(),
): number | false {
  if (!run || !isActiveRun(run)) return false;
  if (hidden) return 12_000;
  return now - Date.parse(run.created_at) < 30_000 ? 1500 : 4000;
}

function subscribeVisibility(change: () => void) {
  document.addEventListener("visibilitychange", change);
  return () => document.removeEventListener("visibilitychange", change);
}

function hiddenNow() {
  return document.visibilityState === "hidden";
}

export function useRunPoller<Run extends Progress>({
  queryKey,
  queryFn,
  enabled,
}: {
  queryKey: QueryKey;
  queryFn: QueryFunction<Run>;
  enabled: boolean;
}) {
  const hidden = useSyncExternalStore(subscribeVisibility, hiddenNow);
  const previousHidden = useRef(hidden);
  const query = useQuery({
    queryKey,
    queryFn,
    enabled,
    retry: false,
    refetchOnWindowFocus: false,
    refetchIntervalInBackground: true,
    refetchInterval: ({ state }) =>
      state.status === "error" ? false : runPollInterval(state.data, hidden),
  });
  const { data, refetch } = query;
  useEffect(() => {
    if (enabled && previousHidden.current && !hidden && isActiveRun(data))
      void refetch();
    previousHidden.current = hidden;
  }, [hidden, enabled, data, refetch]);
  return query;
}
