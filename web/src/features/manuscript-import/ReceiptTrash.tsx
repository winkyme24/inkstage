import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { QuietAction } from "../../shared/Actions";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { PagePicker } from "./Chapters";
import { importKeys } from "./keys";
import styles from "./ManuscriptImport.module.css";

export function ReceiptTrash({
  project,
  ids,
  onRestore,
}: {
  project: string;
  ids: readonly string[];
  onRestore(id?: string): void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(0);
  const [failure, setFailure] = useState<string>();
  const [busy, setBusy] = useState(false);
  const active = useRef(false);
  const deleted = useQuery({
    queryKey: importKeys.deleted(project),
    enabled: open,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET("/api/projects/{project_id}/scenes", {
        params: { path: { project_id: project }, query: { deleted: true } },
        signal,
      });
      return data!;
    },
  });
  const scope = new Set(ids);
  const rows = deleted.data?.filter((scene) => scope.has(scene.id)) ?? [];
  const size = 25;
  const count = Math.ceil(rows.length / size);
  const current = Math.max(0, Math.min(page, count - 1));

  async function restore(scene: components["schemas"]["SceneSummary"]) {
    if (active.current) return;
    active.current = true;
    setBusy(true);
    setFailure(undefined);
    let restoredId: string | undefined;
    try {
      await api.POST("/api/projects/{project_id}/scenes/{scene_id}/restore", {
        params: { path: { project_id: project, scene_id: scene.id } },
        body: { revision: scene.revision },
      });
      restoredId = scene.id;
    } catch (error) {
      if (error instanceof ApiError) setFailure(error.message);
    } finally {
      onRestore(restoredId);
      await deleted.refetch();
      setBusy(false);
      active.current = false;
    }
  }

  return (
    <details
      className={styles.findingGroup}
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>{t("manuscript-import:recentlyDeleted")}</summary>
      {open && (
        <>
          {deleted.isPending && <LoadingState />}
          {deleted.isError && (
            <ErrorState
              heading="h2"
              message={deleted.error.message}
              retry={() => void deleted.refetch()}
            />
          )}
          {failure && <Notice tone="warning">{failure}</Notice>}
          {deleted.isSuccess &&
            (rows.length ? (
              <>
                <ul className={styles.findingList}>
                  {rows
                    .slice(current * size, (current + 1) * size)
                    .map((scene) => (
                      <li key={scene.id} className={styles.titleRow}>
                        {scene.title}
                        <QuietAction
                          disabled={busy}
                          onClick={() => void restore(scene)}
                        >
                          {t("manuscript-import:restoreScene")}
                        </QuietAction>
                      </li>
                    ))}
                </ul>
                <PagePicker page={current} count={count} setPage={setPage} />
              </>
            ) : (
              <p>{t("manuscript-import:noDeletedReceiptScenes")}</p>
            ))}
        </>
      )}
    </details>
  );
}
