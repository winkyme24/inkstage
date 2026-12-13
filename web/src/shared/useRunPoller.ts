import { useEffect, useRef, useSyncExternalStore } from "react";
import { onlineManager, useQuery } from "@tanstack/react-query";
import type { QueryFunction, QueryKey } from "@tanstack/react-query";
import { ApiError } from "../api/errors";

type Progress = { status: string; created_at: string };

export function isActiveRun(run?: Progress) {
  return run?.status === "queued" || run?.status === "running";
}

export function runPollInterval(
  run: Progress | undefined,
  hidden: boolean,
  now = Date.now(),
): number | false {
  if (hidden || !run || !isActiveRun(run)) return false;
  return now - Date.parse(run.created_at) < 30_000 ? 1500 : 4000;
}

function subscribeVisibility(change: () => void) {
  document.addEventListener("visibilitychange", change);
  return () => document.removeEventListener("visibilitychange", change);
}

function hiddenNow() {
  return document.visibilityState === "hidden";
}

function onlineNow() {
  return onlineManager.isOnline();
}

function readCanRecover(error: unknown) {
  return (
    !(error instanceof ApiError) ||
    error.status === 0 ||
    error.status === 429 ||
    error.status >= 500
  );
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
  const online = useSyncExternalStore(onlineManager.subscribe, onlineNow);
  const available = !hidden && online;
  const wasAvailable = useRef(available);
  const lastSuccess = useRef({ hash: "", errorCount: 0 });
  const query = useQuery({
    queryKey,
    queryFn,
    enabled,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    refetchInterval: ({ state, queryHash }) => {
      if (lastSuccess.current.hash !== queryHash || state.status === "success")
        lastSuccess.current = {
          hash: queryHash,
          errorCount: state.errorUpdateCount,
        };
      if (!available || (state.data && !isActiveRun(state.data))) return false;
      if (state.status === "error") {
        if (!readCanRecover(state.error)) return false;
        const failures =
          state.errorUpdateCount - lastSuccess.current.errorCount;
        return 1500 * 2 ** Math.min(4, Math.max(0, failures - 1));
      }
      return runPollInterval(state.data, hidden);
    },
  });
  const { data, error, refetch } = query;
  useEffect(() => {
    if (
      enabled &&
      available &&
      !wasAvailable.current &&
      (!data || isActiveRun(data)) &&
      (!error || readCanRecover(error))
    )
      void refetch({ cancelRefetch: false });
    wasAvailable.current = available;
  }, [available, enabled, data, error, refetch]);
  return query;
}
