import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { ErrorState, LoadingState } from "../../shared/RegionStates";
import { useApi } from "../../shell/api-context";
import { outlineKeys } from "./keys";
import type { TreeNode } from "./outline-data";
import type { Entry } from "./structure";
import styles from "./Outline.module.css";

function Branch({ nodes, language }: { nodes: TreeNode[]; language: string }) {
  return (
    <ul className={styles.trashBranch}>
      {nodes.map((node) => (
        <li key={node.id}>
          <span lang={language}>{node.title}</span>
          {node.children.length > 0 && (
            <Branch nodes={node.children} language={language} />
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
}: {
  project: string;
  language: string;
  index: Map<string, Entry>;
  back: () => void;
  restore: (node: TreeNode) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const list = useQuery({
    queryKey: outlineKeys.trash(project),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/outline/nodes", {
          params: { path: { project_id: project }, query: { deleted: true } },
          signal,
        })
      ).data,
  });
  const nodes = [
    ...(list.data?.tree ?? []),
    ...(list.data?.unplaced ?? []),
  ].sort((a, b) => (b.deleted_at ?? "").localeCompare(a.deleted_at ?? ""));
  function originalVolume(node: TreeNode) {
    let entry = node.parent_id ? index.get(node.parent_id) : undefined;
    while (entry?.node.parent_id) entry = index.get(entry.node.parent_id);
    return entry?.node.title;
  }
  return (
    <section>
      <div className={styles.heading}>
        <h1 ref={heading} tabIndex={-1}>
          {t("outline:recentlyDeleted")}
        </h1>
        <button className={styles.quiet} type="button" onClick={back}>
          {t("outline:backToTree")}
        </button>
      </div>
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
            {nodes.map((node) => (
              <li key={node.id}>
                <div className={styles.heading}>
                  <h2 lang={language}>{node.title}</h2>
                  <span lang={language}>{originalVolume(node)}</span>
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
                  <Branch nodes={node.children} language={language} />
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p>{t("outline:trashEmpty")}</p>
        ))}
    </section>
  );
}
