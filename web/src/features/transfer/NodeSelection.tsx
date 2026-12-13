import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { SelectionList } from "../../shared/Collection";
import { SearchField } from "../../shared/Fields";
import { ErrorState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { isSessionError } from "./api";
import { transferKeys } from "./keys";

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
      <SearchField
        label={t("transfer:nodeSearch")}
        value={search}
        onChange={setSearch}
      />
      {selected && (
        <p role="status">
          {t("transfer:selectedNode", { title: selected.title })}
        </p>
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
          rows={matches.map(({ id, title, depth }) => ({
            id,
            title: "\u2002".repeat(depth) + title,
          }))}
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
