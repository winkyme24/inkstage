import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { QuietAction } from "../../shared/Actions";
import { DataTable } from "../../shared/Collection";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { eraseScene, listDeletedScenes, restoreScene } from "./draft-data";
import { sceneKeys } from "./keys";
import type { Scene, SceneSummary } from "./scene-data";
import { ErasureWarning } from "./VersionHistory";
import styles from "./Scenes.module.css";

export function RecentlyDeletedScenes({
  onBack,
  onRestored,
  placed,
}: {
  onBack: () => void;
  onRestored: (scene: Scene) => Promise<void>;
  placed: readonly SceneSummary[];
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const project = useProject();
  const cache = useQueryClient();
  const [action, setAction] = useState<{
    kind: "restore" | "erase";
    scene: SceneSummary;
  }>();
  const [failure, setFailure] = useState<string>();
  const [erased, setErased] = useState<string>();
  const deleted = useQuery({
    queryKey: sceneKeys.deleted(project.id),
    queryFn: ({ signal }) => listDeletedScenes(api, project.id, signal),
  });
  function select(kind: "restore" | "erase", scene: SceneSummary) {
    setFailure(undefined);
    setAction({ kind, scene });
  }

  function formerPosition(scene: SceneSummary) {
    const position = scene.narrative_pos;
    if (position === null) return t("scenes:unplaced");
    const previous = placed
      .filter(
        ({ narrative_pos }) =>
          narrative_pos !== null && narrative_pos < position,
      )
      .at(-1);
    if (previous) return t("scenes:oldPlaceAfter", { title: previous.title });
    const next = placed.find(
      ({ narrative_pos }) => narrative_pos !== null && narrative_pos > position,
    );
    if (next) return t("scenes:oldPlaceBefore", { title: next.title });
  }

  return (
    <section className={styles.order}>
      <div className={styles.titleLine}>
        <h1>{t("scenes:recentlyDeleted")}</h1>
        <QuietAction onClick={onBack}>{t("scenes:back")}</QuietAction>
      </div>
      {erased && (
        <Notice tone="success">
          {t("scenes:eraseReceipt", { title: erased })}
        </Notice>
      )}
      {deleted.isPending ? (
        <LoadingState />
      ) : deleted.error ? (
        <ErrorState
          message={deleted.error.message}
          retry={() => void deleted.refetch()}
        />
      ) : deleted.data?.length ? (
        <DataTable
          caption={t("scenes:recentlyDeleted")}
          captionStyle="hidden"
          compact
          rows={deleted.data}
          rowId={(scene) => scene.id}
          columns={[
            {
              id: "title",
              kind: "rowHeader",
              label: t("scenes:sceneName"),
              cell: (scene) => (
                <>
                  <div>{scene.title}</div>
                  <small>{formerPosition(scene)}</small>
                </>
              ),
            },
            {
              id: "when",
              label: t("scenes:deletedOn"),
              cell: ({ deleted_at }) =>
                deleted_at
                  ? new Intl.DateTimeFormat(i18n.language, {
                      dateStyle: "medium",
                    }).format(new Date(deleted_at))
                  : null,
            },
            {
              id: "actions",
              kind: "actions",
              label: t("scenes:actions"),
              cell: (scene) => (
                <div className={styles.actions}>
                  <QuietAction onClick={() => select("restore", scene)}>
                    {t("scenes:restore")}
                  </QuietAction>
                  <QuietAction
                    destructive
                    onClick={() => select("erase", scene)}
                  >
                    {t("scenes:eraseScene")}
                  </QuietAction>
                </div>
              ),
            },
          ]}
        />
      ) : (
        <EmptyState
          title={t("scenes:noDeletedScenes")}
          description={t("scenes:deletedScenesHelp")}
        />
      )}
      {action && (
        <ConfirmDialog
          open
          destructive={action.kind === "erase"}
          title={
            action.kind === "erase"
              ? t("scenes:eraseSceneTitle", { title: action.scene.title })
              : t("scenes:restoreTitle", { title: action.scene.title })
          }
          description={
            action.kind === "erase"
              ? t("scenes:eraseSceneHelp")
              : t("scenes:restoreHelp")
          }
          confirmLabel={
            action.kind === "erase"
              ? t("scenes:permanentErase")
              : t("scenes:restore")
          }
          onOpenChange={(open) => {
            if (!open) setAction(undefined);
          }}
          onConfirm={async () => {
            setFailure(undefined);
            try {
              if (action.kind === "erase") {
                await eraseScene(api, project.id, action.scene);
                setErased(action.scene.title);
                await deleted.refetch();
              } else {
                const restored = await restoreScene(
                  api,
                  project.id,
                  action.scene,
                );
                void cache.invalidateQueries({
                  queryKey: sceneKeys.deleted(project.id),
                });
                await onRestored(restored);
              }
              setAction(undefined);
            } catch (error) {
              setFailure(
                error instanceof ApiError
                  ? error.message
                  : t("drafts:actionFailed"),
              );
              await deleted.refetch();
              return false;
            }
          }}
        >
          {action.kind === "erase" && <ErasureWarning />}
          {failure && <Notice tone="warning">{failure}</Notice>}
        </ConfirmDialog>
      )}
    </section>
  );
}
