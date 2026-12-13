import { useMemo, useRef, useState } from "react";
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
  ancestors: readonly string[] = [],
): { id: string; title: string; depth: number; description: string }[] {
  return nodes.flatMap(({ id, title, children }) => {
    const path = [...ancestors, title];
    return [
      { id, title, depth: ancestors.length, description: path.join(" › ") },
      ...flatten(children, path),
    ];
  });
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
          parseAs: "json",
          signal,
        },
      );
      if (!data || Array.isArray(data))
        throw new ApiError(0, "unexpected", t("errors:unexpected"));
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
  const terms = search.trim().toLowerCase().split(/\s+/u);
  const matches = rows.filter(({ description }) =>
    terms.every((term) => description.toLowerCase().includes(term)),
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
        <div className={styles.nodeList}>
          <SelectionList
            label={t("transfer:nodes")}
            rows={matches}
            layout="outline"
            keyboardNavigation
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
        </div>
      )}
      {selectedId && outline.isSuccess && (
        <div className={styles.selection}>
          <p role={selected ? "status" : "alert"}>
            {selected
              ? t("transfer:selectedNode", { title: selected.description })
              : t("transfer:nodeUnavailable")}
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
    </>
  );
}
