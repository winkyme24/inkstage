import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { QuietAction } from "../../shared/Actions";
import { Pagination } from "../../shared/Collection";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { outlineKeys } from "./keys";
import type { DeletedTreeNode, TreeNode } from "./outline-data";
import type { Entry } from "./structure";
import styles from "./Outline.module.css";

const pageSize = 25;

export function DeletedBranches({
  nodes,
  language,
}: {
  nodes: TreeNode[];
  language: string;
}) {
  return (
    <ul className={styles.trashBranch} role="list">
      {nodes.map((node) => (
        <li key={node.id}>
          <span lang={language}>{node.title}</span>
          {node.children.length > 0 && (
            <DeletedBranches nodes={node.children} language={language} />
          )}
        </li>
      ))}
    </ul>
  );
}

export function OutlineTrash({
  project,
  language,
  index,
  back,
  restore,
  receipt,
}: {
  project: string;
  language: string;
  index: Map<string, Entry>;
  back: () => void;
  restore: (node: DeletedTreeNode) => void;
  receipt: ReactNode;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [page, setPage] = useState(1);
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const list = useQuery({
    queryKey: outlineKeys.trashPage(project, page),
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(
        "/api/projects/{project_id}/outline/nodes",
        {
          params: {
            path: { project_id: project },
            query: {
              deleted: true,
              offset: (page - 1) * pageSize,
              limit: pageSize + 1,
            },
          },
          signal,
        },
      );
      if (!Array.isArray(data))
        throw new ApiError(0, "unexpected", t("errors:unexpected"));
      return data;
    },
  });
  const nodes = list.data?.slice(0, pageSize) ?? [];
  const hasNext = (list.data?.length ?? 0) > pageSize;
  useEffect(() => {
    if (page > 1 && list.data?.length === 0) setPage(page - 1);
  }, [list.data, page]);
  function originalVolume(node: DeletedTreeNode) {
    let entry = node.parent_id ? index.get(node.parent_id) : undefined;
    while (entry?.node.parent_id) entry = index.get(entry.node.parent_id);
    return entry?.node.title;
  }
  return (
    <section className={styles.trash}>
      <div className={styles.trashHeading}>
        <h1 ref={heading} tabIndex={-1}>
          {t("outline:recentlyDeleted")}
        </h1>
        <QuietAction onClick={back}>{t("outline:backToTree")}</QuietAction>
      </div>
      {receipt}
      {list.isPending && <LoadingState />}
      {list.error && !list.data && (
        <ErrorState
          heading="h2"
          message={list.error.message}
          retry={() => void list.refetch()}
        />
      )}
      {list.data &&
        (nodes.length ? (
          <ul className={styles.trashList}>
            {nodes.map((node) => {
              const volume = originalVolume(node);
              return (
                <li key={node.id}>
                  <div className={styles.trashRow}>
                    <h2 lang={language}>{node.title}</h2>
                    {volume && <span lang={language}>{volume}</span>}
                    <button
                      type="button"
                      aria-label={t("outline:restoreNamed", {
                        title: node.title,
                      })}
                      onClick={() => restore(node)}
                    >
                      {t("outline:restore")}
                    </button>
                  </div>
                  {node.children.length > 0 && (
                    <DeletedBranches
                      nodes={node.children}
                      language={language}
                    />
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <p>{t("outline:trashEmpty")}</p>
        ))}
      {(page > 1 || hasNext) && (
        <Pagination
          page={page}
          onPrevious={page > 1 ? () => setPage(page - 1) : undefined}
          onNext={hasNext ? () => setPage(page + 1) : undefined}
        />
      )}
    </section>
  );
}
