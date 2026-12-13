import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { QuietAction } from "../../shared/Actions";
import { SelectionList } from "../../shared/Collection";
import { SearchField } from "../../shared/Fields";
import { ErrorState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { isSessionError } from "./api";
import { transferKeys } from "./keys";
import styles from "./TransferScreen.module.css";

type Node = components["schemas"]["TreeNode"];

function flatten(
  nodes: readonly Node[],
  depth = 0,
): { id: string; title: string; depth: number }[] {
  return nodes.flatMap(({ id, title, children }) => [
    { id, title, depth },
    ...flatten(children, depth + 1),
  ]);
}

export function NodeSelection({
  projectId,
  selectedId,
  onSelect,
}: {
  projectId: string;
  selectedId?: string;
  onSelect: (id: string | undefined) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const searchField = useRef<HTMLDivElement>(null);
  const [search, setSearch] = useState("");
  const outline = useQuery({
    queryKey: transferKeys.outline(projectId),
    retry: false,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(
        "/api/projects/{project_id}/outline/nodes",
        {
          params: { path: { project_id: projectId } },
          signal,
        },
      );
      if (!data) throw new Error("Missing outline");
      return data;
    },
  });
  const rows = useMemo(
    () =>
      outline.data
        ? flatten([...outline.data.tree, ...outline.data.unplaced])
        : [],
    [outline.data],
  );
  const selected = rows.find(({ id }) => id === selectedId);
  useEffect(() => {
    if (outline.isSuccess && selectedId && !selected) onSelect(undefined);
  }, [outline.isSuccess, selectedId, selected, onSelect]);
  const query = search.trim().toLowerCase();
  const matches = rows.filter(({ title }) =>
    title.toLowerCase().includes(query),
  );

  return (
    <>
      <p>{t("transfer:nodeHelp")}</p>
      <div ref={searchField}>
        <SearchField
          label={t("transfer:nodeSearch")}
          value={search}
          onChange={setSearch}
        />
      </div>
      {selected && (
        <div className={styles.selection}>
          <p role="status">
            {t("transfer:selectedNode", { title: selected.title })}
          </p>
          <QuietAction
            onClick={() => {
              searchField.current?.querySelector("input")?.focus();
              onSelect(undefined);
            }}
          >
            {t("transfer:clearNode")}
          </QuietAction>
        </div>
      )}
      {outline.isError && !isSessionError(outline.error) ? (
        <ErrorState
          heading="h3"
          message={
            outline.error instanceof ApiError
              ? outline.error.message
              : t("errors:unexpected")
          }
          retry={() => void outline.refetch()}
        />
      ) : (
        <SelectionList
          label={t("transfer:nodes")}
          rows={matches}
          layout="outline"
          selectedId={selectedId}
          onSelect={onSelect}
          state={
            outline.isPending
              ? "loading"
              : outline.isFetching
                ? "refreshing"
                : "ready"
          }
          empty={
            <p>
              {rows.length ? t("transfer:noMatches") : t("transfer:noNodes")}
            </p>
          }
        />
      )}
    </>
  );
}
