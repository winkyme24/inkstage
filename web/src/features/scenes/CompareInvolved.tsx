import { useQueries } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { sceneKeys } from "./keys";
import type { Scene } from "./scene-data";
import styles from "./SceneDraft.module.css";

export function CompareInvolved({ scene }: { scene: Scene }) {
  const { t } = useTranslation();
  const project = useProject();
  const api = useApi();
  const ids = [
    ...new Set([
      ...scene.cast.map(({ character_id }) => character_id),
      ...(scene.place_id ? [scene.place_id] : []),
      ...(scene.brief.extra_card_ids ?? []),
    ]),
  ];
  const cards = useQueries({
    queries: ids.map((id) => ({
      queryKey: sceneKeys.card(project.id, id),
      queryFn: async ({ signal }: { signal: AbortSignal }) =>
        (
          await api.GET("/api/projects/{project_id}/entities/{entity_id}", {
            params: { path: { project_id: project.id, entity_id: id } },
            signal,
          })
        ).data,
    })),
  });
  return (
    <aside className={styles.compareInvolved} aria-label={t("scenes:involved")}>
      <h2>{t("scenes:involved")}</h2>
      <ul>
        {cards.map(
          ({ data }) =>
            data && (
              <li key={data.id} lang={project.writing_language}>
                {data.name}
              </li>
            ),
        )}
      </ul>
    </aside>
  );
}
