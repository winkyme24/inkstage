import { replaceEqualDeep } from "@tanstack/react-query";
import type { QueryClient, QueryKey } from "@tanstack/react-query";

function hasRevision(record: unknown): record is { revision: number } {
  return (
    typeof record === "object" &&
    record !== null &&
    "revision" in record &&
    typeof record.revision === "number"
  );
}

export function keepNewestRevision(previous: unknown, incoming: unknown) {
  if (
    hasRevision(previous) &&
    hasRevision(incoming) &&
    previous.revision > incoming.revision
  )
    return previous;
  return replaceEqualDeep(previous, incoming);
}

export function cacheConfirmedRecord<T>(
  cache: QueryClient,
  key: QueryKey,
  update: T | ((previous: T | undefined) => T | undefined),
) {
  // Cancel earlier reads before publishing the save. This also ignores a
  // response from a request whose transport cannot be aborted.
  void cache.cancelQueries({ queryKey: key, exact: true });
  cache.setQueryData<T>(key, update);
}

export function cacheVersionedRecord<T extends { revision: number }>(
  cache: QueryClient,
  key: QueryKey,
  record: T,
) {
  const previous = cache.getQueryData<T>(key);
  if (previous && previous.revision > record.revision) return;
  cacheConfirmedRecord(cache, key, record);
}
