import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { ApiError } from "../../api/errors";
import { QuietAction, QuietLink } from "../../shared/Actions";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { sceneKeys } from "./keys";
import { loadScenes, scenePath } from "./scene-data";
import styles from "./Scenes.module.css";

export function WrittenAs({
  nodeId,
  sceneIds,
  beforeCreate,
  onCreated,
}: {
  nodeId: string;
  sceneIds: readonly string[];
  beforeCreate: () => Promise<unknown>;
  onCreated: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const pending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string>();
  const scenes = useQuery({
    queryKey: sceneKeys.list(project.id),
    queryFn: ({ signal }) => loadScenes(api, project.id, signal),
    enabled: sceneIds.length > 0,
  });
  const linked = (scenes.data ?? []).filter(
    (scene) =>
      sceneIds.includes(scene.id) || scene.outline_node_ids?.includes(nodeId),
  );

  async function create() {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setFailure(undefined);
    try {
      await beforeCreate();
      const { data } = await api.POST("/api/projects/{project_id}/scenes", {
        params: { path: { project_id: project.id } },
        body: { node_id: nodeId },
      });
      if (!data) throw new Error("Missing scene response");
      void cache.invalidateQueries({ queryKey: sceneKeys.list(project.id) });
      onCreated();
      void navigate(scenePath(project.id, data.id) + "?view=write");
    } catch (error) {
      setFailure(
        error instanceof ApiError ? error.message : t("drafts:actionFailed"),
      );
      if (error instanceof ApiError && error.status === 0) {
        // A request that was sent may have succeeded. Show the scene if it exists.
        onCreated();
        await scenes.refetch();
      }
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return (
    <section className={styles.writtenAs}>
      <h2>{t("scenes:writtenAs")}</h2>
      {linked.length > 0 && (
        <ul className={styles.links}>
          {linked.map((scene) => (
            <li key={scene.id}>
              <QuietLink
                to={scenePath(project.id, scene.id)}
                lang={project.writing_language}
              >
                {scene.title}
              </QuietLink>
            </li>
          ))}
        </ul>
      )}
      {scenes.isLoading && <span role="status">{t("common:loading")}</span>}
      {scenes.error && (
        <Notice
          tone="warning"
          action={
            <QuietAction onClick={() => void scenes.refetch()}>
              {t("common:retry")}
            </QuietAction>
          }
        >
          {scenes.error.message}
        </Notice>
      )}
      <QuietAction disabled={busy} onClick={() => void create()}>
        {t("scenes:writeThis")}
      </QuietAction>
      {failure && <Notice tone="warning">{failure}</Notice>}
    </section>
  );
}
