import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, fieldErrors } from "../../api/errors";
import { ConfirmDialog } from "../../shared/Dialog";
import { Field } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { DeletedBranches } from "./OutlineTrash";
import { addNode, cleanText, pathFor } from "./outline-data";
import type { TreeNode } from "./outline-data";
import { canMove, descendants, near } from "./structure";
import type { Entry, Placement, Relation } from "./structure";
import styles from "./Outline.module.css";

const topLevel = "$root";

export type Operation =
  | { kind: "create"; placement?: Placement; unplaced?: boolean }
  | { kind: "delete" | "restore"; node: TreeNode }
  | { kind: "move"; source: Entry; target?: string; relation?: Relation }
  | { kind: "unplace"; source: Entry };

export function StructureDialog({
  action,
  project,
  language,
  index,
  close,
  refresh,
  complete,
  restoreFocus,
}: {
  action: Operation;
  project: string;
  language: string;
  index: Map<string, Entry>;
  close: () => void;
  refresh: () => Promise<void>;
  complete: (id: string | undefined) => void;
  restoreFocus: () => HTMLElement | null | undefined;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [title, setTitle] = useState("");
  const [target, setTarget] = useState(
    action.kind === "move"
      ? (action.target ?? (action.source.placed ? "" : topLevel))
      : "",
  );
  const [relation, setRelation] = useState<Relation>(
    action.kind === "move" ? (action.relation ?? "after") : "after",
  );
  const [error, setError] = useState<ApiError>();
  const [missing, setMissing] = useState(false);
  const [reopen, setReopen] = useState(false);
  const candidate = index.get(target);
  const destinations =
    action.kind === "move"
      ? [...index.values()].filter((entry) =>
          canMove(action.source, entry, relation, index),
        )
      : [];
  const titleError = error && fieldErrors(error, i18n, ["title"]).title;
  const label = {
    create: t("outline:add"),
    move:
      action.kind === "move" && !action.source.placed
        ? t("outline:place")
        : t("outline:move"),
    unplace: t("outline:takeOut"),
    delete: t("outline:delete"),
    restore: t("outline:restoreConfirm"),
  }[action.kind];
  const number =
    action.kind === "delete" || action.kind === "restore"
      ? descendants(action.node)
      : 0;

  async function confirm() {
    if (reopen) return false;
    try {
      let id: string | undefined;
      switch (action.kind) {
        case "create": {
          if (!title.trim()) {
            setMissing(true);
            return false;
          }
          id = (
            await addNode(
              api,
              project,
              { title },
              action.unplaced,
              action.placement,
            )
          ).id;
          break;
        }
        case "delete":
          await api.DELETE(
            "/api/projects/{project_id}/outline/nodes/{node_id}",
            {
              params: {
                path: pathFor(project, action.node.id),
                query: { revision: action.node.revision },
              },
            },
          );
          break;
        case "restore": {
          const restored = await api.POST(
            "/api/projects/{project_id}/outline/nodes/{node_id}/restore",
            {
              params: { path: pathFor(project, action.node.id) },
            },
          );
          if (restored.data?.id !== action.node.id)
            throw new ApiError(
              0,
              "unexpected",
              t("errors:writeOutcomeUnknown"),
            );
          id = restored.data.id;
          break;
        }
        case "unplace":
        case "move": {
          if (
            action.kind === "move" &&
            target !== topLevel &&
            (!candidate || !canMove(action.source, candidate, relation, index))
          ) {
            setMissing(true);
            return false;
          }
          const placement =
            action.kind === "move"
              ? candidate
                ? near(candidate, relation)
                : { parent_id: null }
              : {};
          const moved = await api.POST(
            "/api/projects/{project_id}/outline/nodes/{node_id}/move",
            {
              params: { path: pathFor(project, action.source.node.id) },
              body: {
                ...placement,
                unplace: action.kind === "unplace",
                revision: action.source.node.revision,
              },
            },
          );
          if (moved.data?.id !== action.source.node.id)
            throw new ApiError(
              0,
              "unexpected",
              t("errors:writeOutcomeUnknown"),
            );
          id = moved.data.id;
          break;
        }
      }
      await refresh();
      complete(id);
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === "AbortError")
        return false;
      if (
        failure instanceof ApiError &&
        [
          "auth.authentication_required",
          "auth.password_change_required",
          "auth.origin_not_allowed",
        ].includes(failure.code)
      )
        return false;
      const issue =
        failure instanceof ApiError
          ? failure
          : new ApiError(0, "unexpected", t("errors:unexpected"));
      setError(issue);
      if (["revision_conflict", "network", "unexpected"].includes(issue.code)) {
        setReopen(true);
        await refresh();
      }
      return false;
    }
  }

  return (
    <ConfirmDialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
      title={
        action.kind === "create"
          ? t("outline:newNode")
          : action.kind === "restore"
            ? t("outline:restoreTitle", { title: action.node.title })
            : label
      }
      description={
        action.kind === "delete"
          ? t("outline:deleteQuestion", {
              title: action.node.title,
              count: number,
            })
          : action.kind === "restore"
            ? t("outline:restoreQuestion", {
                count: number,
              })
            : action.kind === "move"
              ? t("outline:depthLimit")
              : undefined
      }
      confirmLabel={label}
      restoreFocus={restoreFocus}
      destructive={action.kind === "delete"}
      onConfirm={confirm}
    >
      {action.kind === "restore" && number > 0 && (
        <div className={styles.restoreContents}>
          <DeletedBranches nodes={action.node.children} language={language} />
        </div>
      )}
      {action.kind === "create" && (
        <Field
          label={t("outline:title")}
          error={
            titleError || (missing ? t("outline:titleRequired") : undefined)
          }
          control={(props) => (
            <input
              {...props}
              value={title}
              onChange={(event) => {
                setTitle(cleanText(event.currentTarget.value));
                setMissing(false);
                setError(undefined);
              }}
            />
          )}
        />
      )}
      {action.kind === "move" && (
        <>
          <Field
            label={t("outline:placement")}
            control={(props) => (
              <select
                {...props}
                value={relation}
                onChange={(event) => {
                  setRelation(event.currentTarget.value as Relation);
                  setMissing(false);
                }}
              >
                <option value="before">{t("outline:before")}</option>
                <option value="after">{t("outline:after")}</option>
                <option value="under">{t("outline:under")}</option>
              </select>
            )}
          />
          <Field
            label={t("outline:destination")}
            error={missing ? t("outline:chooseDestination") : undefined}
            control={(props) => (
              <select
                {...props}
                value={
                  target === topLevel ||
                  destinations.some((entry) => entry.node.id === target)
                    ? target
                    : ""
                }
                onChange={(event) => {
                  setTarget(event.currentTarget.value);
                  setMissing(false);
                }}
              >
                <option value="">{t("outline:chooseDestination")}</option>
                <option value={topLevel}>{t("outline:topLevelEnd")}</option>
                {destinations.map(({ node }) => (
                  <option key={node.id} value={node.id}>
                    {node.title}
                  </option>
                ))}
              </select>
            )}
          />
        </>
      )}
      {error && !titleError && <Notice tone="warning">{error.message}</Notice>}
      {reopen && <p>{t("outline:openActionAgain")}</p>}
    </ConfirmDialog>
  );
}
