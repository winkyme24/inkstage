import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { PrimaryAction, QuietAction, QuietLink } from "../../shared/Actions";
import { DataTable } from "../../shared/Collection";
import { Dialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import type { DraftStore } from "../../shared/draft-store";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { exportAddress, inspectExport } from "../transfer/public";
import type { ExportOptions } from "../transfer/public";
import { loadAssembly, proseResource } from "./draft-data";
import { sceneKeys } from "./keys";
import { scenePath } from "./scene-data";
import type { SceneSummary } from "./scene-data";

export function SceneExport({
  scenes,
  store,
  onClose,
}: {
  scenes: SceneSummary[];
  store: DraftStore;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const project = useProject();
  const account = useSignedInUser();
  const [subset, setSubset] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const ids = subset
    ? scenes.filter(({ id }) => selected.includes(id)).map(({ id }) => id)
    : [];
  const [error, setError] = useState<string>();
  const [checking, setChecking] = useState(false);
  const request = useRef<AbortController | undefined>(undefined);
  const link = useRef<HTMLAnchorElement>(null);
  useEffect(() => () => request.current?.abort(), []);
  const report = useQuery({
    queryKey: sceneKeys.assembly(project.id, ids),
    queryFn: ({ signal }) => loadAssembly(api, project.id, ids, signal),
    enabled: !subset || ids.length > 0,
    staleTime: 0,
  });
  const options: ExportOptions = subset
    ? { scope: "scenes", scene_id: ids, format: "markdown" }
    : { scope: "project", format: "markdown" };
  const warning = store
    .list(account.id)
    .some(
      ({ scope }) =>
        scope.projectId === project.id &&
        scope.resource === proseResource &&
        (!subset || ids.includes(scope.resourceId)),
    );
  const data = report.data;
  const types = data
    ? [
        {
          ids: data.not_chosen ?? [],
          label: t("scenes:reportNotChosen"),
          result: t("scenes:reportNotChosenResult"),
        },
        {
          ids: data.unplaced ?? [],
          label: t("scenes:unplaced"),
          result: t("scenes:reportUnplacedResult"),
        },
        {
          ids: data.draft_differs ?? [],
          label: t("scenes:draftDiffersHelp"),
          result: t("scenes:reportDiffersResult"),
          edit: true,
        },
        {
          ids: data.unfinished ?? [],
          label: t("scenes:unfinished"),
          result: t("scenes:reportUnfinishedResult"),
        },
      ]
    : [];
  const entries = types.flatMap(({ ids, ...type }) =>
    ids.map((id) => ({
      id,
      ...type,
      title:
        scenes.find((scene) => scene.id === id)?.title ??
        t("scenes:unavailableScene"),
    })),
  );

  async function download() {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setChecking(true);
    setError(undefined);
    try {
      await inspectExport(api, project.id, options, controller.signal);
      if (!controller.signal.aborted) link.current?.click();
    } catch (error) {
      if (!controller.signal.aborted)
        setError(
          error instanceof ApiError ? error.message : t("drafts:actionFailed"),
        );
    } finally {
      request.current = undefined;
      setChecking(false);
    }
  }

  return (
    <Dialog
      open
      wide
      busy={checking}
      title={t("scenes:exportReport")}
      description={t("scenes:exportHelp")}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      actions={
        <>
          <QuietAction disabled={checking} onClick={onClose}>
            {t("scenes:back")}
          </QuietAction>
          <PrimaryAction
            disabled={
              checking || !data || report.isError || (subset && !ids.length)
            }
            onClick={() => void download()}
          >
            {t("transfer:downloadMarkdown")}
          </PrimaryAction>
        </>
      }
    >
      <a href={exportAddress(project.id, options)} ref={link} download hidden />
      <Field
        label={t("scenes:exportScope")}
        control={(props) => (
          <select
            {...props}
            value={subset ? "subset" : "all"}
            disabled={checking}
            onChange={(event) =>
              setSubset(event.currentTarget.value === "subset")
            }
          >
            <option value="all">{t("scenes:allScenes")}</option>
            <option value="subset">{t("scenes:selectScenes")}</option>
          </select>
        )}
      />
      {subset && (
        <fieldset disabled={checking}>
          <legend>{t("scenes:selectScenes")}</legend>
          {scenes.map((scene) => (
            <div key={scene.id}>
              <label>
                <input
                  type="checkbox"
                  checked={selected.includes(scene.id)}
                  onChange={(event) => {
                    setSelected(
                      event.currentTarget.checked
                        ? [...selected, scene.id]
                        : selected.filter((id) => id !== scene.id),
                    );
                  }}
                />{" "}
                {scene.title}
              </label>
            </div>
          ))}
        </fieldset>
      )}
      {warning && (
        <Notice tone="warning">{t("scenes:exportLocalDrafts")}</Notice>
      )}
      {subset && !ids.length ? null : report.isPending ? (
        <LoadingState />
      ) : report.error ? (
        <ErrorState
          message={report.error.message}
          retry={() => void report.refetch()}
        />
      ) : entries.length ? (
        <DataTable
          compact
          caption={t("scenes:exportReport")}
          captionStyle="hidden"
          rows={entries}
          rowId={(entry) => entry.id + entry.label}
          columns={[
            {
              id: "scene",
              label: t("scenes:sceneName"),
              kind: "rowHeader",
              cell: (row) => row.title,
            },
            {
              id: "case",
              label: t("scenes:reportCase"),
              cell: (row) => row.label,
            },
            {
              id: "result",
              label: t("scenes:reportFile"),
              cell: (row) => row.result,
            },
            {
              id: "action",
              label: t("scenes:actions"),
              kind: "actions",
              cell: (row) =>
                row.edit ? (
                  <QuietLink
                    to={scenePath(project.id, row.id) + "?view=write"}
                    onClick={onClose}
                  >
                    {t("scenes:workingDraft")}
                  </QuietLink>
                ) : null,
            },
          ]}
        />
      ) : (
        <p>{t("scenes:reportClear")}</p>
      )}
      {error && <Notice tone="warning">{error}</Notice>}
    </Dialog>
  );
}
