import { useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import type { KeyboardEvent } from "react";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { useProject } from "../../shell/project-context";
import { ideasKey } from "./keys";

export type Idea = components["schemas"]["IdeaOutput"];
export type IdeaStatus = components["schemas"]["IdeaStatus"];

export const ideaTextLimit = 4000;
export const nodeTitleLimit = 200;
export const pageSize = 12;

export function ideaPath(projectId: string, ideaId?: string) {
  const base = `/p/${projectId}/ideas`;
  return ideaId ? `${base}/${ideaId}` : base;
}

export function useRefreshIdeas() {
  const query = useQueryClient();
  const { id } = useProject();
  return (includeTrash = false) =>
    Promise.all([
      query.invalidateQueries({ queryKey: ideasKey.resource(id) }),
      ...(includeTrash
        ? [query.invalidateQueries({ queryKey: ideasKey.deleted(id) })]
        : []),
    ]);
}

export function visibleFailure(error: unknown) {
  if (
    error instanceof ApiError &&
    error.status !== 401 &&
    error.code !== "auth.password_change_required" &&
    error.code !== "auth.origin_not_allowed"
  ) {
    return error;
  }
}

export function outcomeUnknown(error: unknown) {
  return (
    error instanceof ApiError &&
    (error.code === "network" || error.code === "unexpected")
  );
}

export function useCompositionGuard() {
  const composing = useRef(false);
  return {
    composing,
    events: {
      onCompositionStart: () => {
        composing.current = true;
      },
      onCompositionEnd: () => {
        composing.current = false;
      },
    },
    blocksEnter: (event: KeyboardEvent) =>
      event.key === "Enter" &&
      (composing.current ||
        event.nativeEvent.isComposing ||
        event.keyCode === 229),
  };
}

export function hasDraftText(value: string, limit: number) {
  return Boolean(value.trim()) && Array.from(value).length <= limit;
}
