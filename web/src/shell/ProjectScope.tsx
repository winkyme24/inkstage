import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { useTranslation } from "react-i18next";
import { ApiError } from "../api/errors";
import { keys } from "../api/keys";
import { ErrorState, LoadingState } from "../shared/RegionStates";
import { useApi } from "./api-context";
import { forgetProject, rememberProject } from "./last-project";
import { ProjectContext } from "./project-context";
import { useSignedInUser } from "./user-context";

export function ProjectScope({
  projectId,
  children,
  frame,
}: {
  projectId: string;
  children: ReactNode;
  frame: (
    content: ReactNode,
    title?: ReactNode,
    projectMissing?: boolean,
  ) => ReactNode;
}) {
  const api = useApi();
  const { t } = useTranslation();
  const { id: userId } = useSignedInUser();
  const { data, error, refetch } = useQuery({
    queryKey: keys.project(projectId),
    staleTime: Infinity,
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{identifier}", {
          params: { path: { identifier: projectId } },
          signal,
        })
      ).data,
  });
  const malformed = error instanceof ApiError && error.status === 422;
  const missing =
    malformed || (error instanceof ApiError && error.code === "not_found");

  useEffect(() => {
    if (missing) forgetProject(userId, projectId);
    else if (data && !error) rememberProject(userId, data.id);
  }, [data, error, missing, projectId, userId]);

  if (error && (!data || missing)) {
    return frame(
      <ErrorState
        message={malformed ? t("shell:projectNotFound") : error.message}
        retry={missing ? undefined : () => void refetch()}
      >
        <p>
          <Link to="/projects">{t("shell:projects")}</Link>
        </p>
      </ErrorState>,
      undefined,
      missing,
    );
  }
  if (!data) return frame(<LoadingState />);
  return frame(
    <ProjectContext.Provider key={data.id} value={data}>
      {children}
    </ProjectContext.Provider>,
    <span lang={data.writing_language}>{data.name}</span>,
  );
}
