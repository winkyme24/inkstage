import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import type { components } from "../../api/schema";
import { SelectionList } from "../../shared/Collection";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { EmptyState, ErrorState } from "../../shared/RegionStates";
import { AccountPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { forgetProject, projectPath } from "../../shell/last-project";
import { useNotify } from "../../shell/notifications";
import { useSignedInUser } from "../../shell/user-context";
import { visibleError } from "./form";
import { projectListKeys } from "./keys";
import { ProjectImportDialog, ProjectNameDialog } from "./ProjectForms";
import styles from "./Projects.module.css";

type Project = components["schemas"]["ProjectOutput"];
type ListedProject = Project | components["schemas"]["DeletedProjectOutput"];
type ProjectInput = components["schemas"]["ProjectCreate"];
type Action =
  | { kind: "create" | "import" }
  | { kind: "rename" | "delete" | "restore"; project: Project };
const pageSize = 10;

function ProjectList({
  deleted = false,
  actions,
  empty,
  onOpen,
  frame,
}: {
  deleted?: boolean;
  actions: (project: ListedProject) => ReactNode;
  empty: ReactNode;
  onOpen?: (id: string) => void;
  frame?: (content: ReactNode, showActions: boolean) => ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: projectListKeys.page(deleted, page),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects", {
          params: {
            query: {
              deleted,
              offset: (page - 1) * pageSize,
              limit: pageSize + 1,
            },
          },
          signal,
        })
      ).data ?? [],
    placeholderData: keepPreviousData,
  });
  useEffect(() => {
    if (page > 1 && list.data?.length === 0 && !list.isPlaceholderData) {
      setPage(page - 1);
    }
  }, [list.data, list.isPlaceholderData, page]);

  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" });
  const languages = new Intl.DisplayNames(i18n.language, { type: "language" });
  const rows = (list.data ?? []).slice(0, pageSize).map((project) => {
    let writingLanguage = project.writing_language;
    try {
      writingLanguage = languages.of(writingLanguage) ?? writingLanguage;
    } catch (error) {
      if (!(error instanceof RangeError)) throw error;
    }
    const when =
      deleted && "deleted_at" in project
        ? project.deleted_at
        : project.updated_at;
    return {
      id: project.id,
      title: project.name,
      language: project.writing_language,
      stamp: Array.from(project.name.trim())[0]?.toLocaleUpperCase(),
      meta: (
        <>
          <span>{writingLanguage}</span>
          <time dateTime={when}>
            {deleted
              ? t("projects:deletedAt", { date: date.format(new Date(when)) })
              : t("projects:updatedAt", { date: date.format(new Date(when)) })}
          </time>
        </>
      ),
      actions: actions(project),
    };
  });
  const hasNext = (list.data?.length ?? 0) > pageSize;
  function turn(change: number) {
    if (!list.isPlaceholderData) setPage((current) => current + change);
  }

  const failure = list.error && visibleError(list.error);
  const content = (
    <>
      {failure && (
        <div className={styles.loadRegion}>
          <ErrorState
            heading="h2"
            message={failure.message}
            retry={() => void list.refetch()}
          />
        </div>
      )}
      {(!failure || list.data) && (
        <SelectionList
          label={deleted ? t("projects:trash") : t("projects:activeList")}
          rows={rows}
          onSelect={onOpen}
          density={
            page > 1 || hasNext || rows.length === pageSize
              ? "compact"
              : undefined
          }
          state={
            list.isPending
              ? "loading"
              : list.isFetching
                ? "refreshing"
                : "ready"
          }
          empty={failure ? undefined : empty}
          paging={
            page > 1 || hasNext
              ? {
                  page,
                  onPrevious: page > 1 ? () => turn(-1) : undefined,
                  onNext: hasNext ? () => turn(1) : undefined,
                }
              : undefined
          }
        />
      )}
    </>
  );
  return frame ? frame(content, rows.length > 0 || Boolean(failure)) : content;
}

export function ProjectsScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const user = useSignedInUser();
  const notify = useNotify();
  const navigate = useNavigate();
  const [action, setAction] = useState<Action>();
  const [showDeleted, setShowDeleted] = useState(false);
  const deletedId = useId();

  function close() {
    setAction(undefined);
  }
  function changed() {
    void cache.invalidateQueries({ queryKey: projectListKeys.all });
  }
  function open(id: string) {
    void navigate(projectPath(id));
  }

  async function save(input: ProjectInput) {
    if (!action) return;
    try {
      if (action.kind === "create") {
        const { data } = await api.POST("/api/projects", { body: input });
        changed();
        close();
        if (data) open(data.id);
      } else if (action.kind === "rename") {
        await api.PATCH("/api/projects/{identifier}", {
          params: { path: { identifier: action.project.id } },
          body: { name: input.name },
        });
        changed();
        void cache.invalidateQueries({
          queryKey: projectListKeys.project(action.project.id),
        });
        close();
        notify.saved();
      }
    } catch (error) {
      const failure = visibleError(error);
      if (failure?.code === "network" || failure?.code === "unexpected") {
        changed();
        if (action.kind === "rename")
          void cache.invalidateQueries({
            queryKey: projectListKeys.project(action.project.id),
          });
      }
      throw error;
    }
  }

  async function changeDeletion(project: Project, restore: boolean) {
    const params = { path: { identifier: project.id } };
    if (restore) {
      await api.POST("/api/projects/{identifier}/restore", { params });
    } else {
      await api.DELETE("/api/projects/{identifier}", { params });
      forgetProject(user.id, project.id);
    }
    changed();
    void cache.invalidateQueries({
      queryKey: projectListKeys.project(project.id),
    });
    close();
    notify.saved();
  }

  const starts = (
    <div className={styles.rowActions}>
      <button
        className={styles.primary}
        type="button"
        onClick={() => setAction({ kind: "create" })}
      >
        {t("projects:create")}
      </button>
      <button type="button" onClick={() => setAction({ kind: "import" })}>
        {t("projects:import")}
      </button>
    </div>
  );

  return (
    <div className={styles.list}>
      <ProjectList
        onOpen={open}
        frame={(list, showActions) => (
          <AccountPage
            title={t("projects:title")}
            actions={showActions ? starts : undefined}
          >
            {list}
            <section className={styles.deleted}>
              <button
                type="button"
                aria-controls={deletedId}
                aria-expanded={showDeleted}
                onClick={() => setShowDeleted((open) => !open)}
              >
                {t("projects:trash")}
              </button>
              <div id={deletedId}>
                {showDeleted && (
                  <ProjectList
                    deleted
                    empty={<p>{t("projects:trashEmpty")}</p>}
                    actions={(project) => (
                      <button
                        type="button"
                        aria-label={t("projects:restoreNamed", {
                          name: project.name,
                        })}
                        onClick={() => setAction({ kind: "restore", project })}
                      >
                        {t("projects:restore")}
                      </button>
                    )}
                  />
                )}
              </div>
            </section>
          </AccountPage>
        )}
        actions={(project) => (
          <div className={styles.rowActions}>
            <button
              type="button"
              aria-label={t("projects:renameNamed", { name: project.name })}
              onClick={() => setAction({ kind: "rename", project })}
            >
              {t("projects:renameAction")}
            </button>
            <button
              type="button"
              aria-label={t("projects:deleteNamed", { name: project.name })}
              onClick={() => setAction({ kind: "delete", project })}
            >
              {t("projects:deleteAction")}
            </button>
          </div>
        )}
        empty={
          <EmptyState
            heading="h2"
            illustrated
            title={t("projects:empty.title")}
            description={t("projects:empty.description")}
            actions={starts}
          />
        }
      />
      {action?.kind === "create" && (
        <ProjectNameDialog close={close} save={save} />
      )}
      {action?.kind === "rename" && (
        <ProjectNameDialog
          key={action.project.id}
          project={action.project}
          close={close}
          save={save}
        />
      )}
      {action?.kind === "import" && (
        <ProjectImportDialog close={close} changed={changed} />
      )}
      {(action?.kind === "delete" || action?.kind === "restore") && (
        <ProjectDeletionDialog
          project={action.project}
          restoring={action.kind === "restore"}
          close={close}
          changed={changed}
          confirm={() =>
            changeDeletion(action.project, action.kind === "restore")
          }
        />
      )}
    </div>
  );
}

function ProjectDeletionDialog({
  project,
  restoring,
  close,
  changed,
  confirm,
}: {
  project: Project;
  restoring: boolean;
  close: () => void;
  changed: () => void;
  confirm: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [error, setError] = useState<string>();
  const [exporting, setExporting] = useState(false);

  async function exportBundle() {
    if (exporting) return;
    setExporting(true);
    setError(undefined);
    try {
      const { data, response } = await api.GET(
        "/api/projects/{project_id}/export",
        {
          params: {
            path: { project_id: project.id },
            query: { format: "bundle" },
          },
          parseAs: "blob",
        },
      );
      if (!data) return;
      const url = URL.createObjectURL(data);
      const download = document.createElement("a");
      download.href = url;
      download.download =
        response.headers
          .get("Content-Disposition")
          ?.match(/filename="([^"]+)"/u)?.[1] ?? "inkstage-project.json";
      download.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (failure) {
      setError(visibleError(failure)?.message);
    } finally {
      setExporting(false);
    }
  }

  return (
    <ConfirmDialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
      busy={exporting}
      title={
        restoring
          ? t("projects:restoreNamed", { name: project.name })
          : t("projects:deleteNamed", { name: project.name })
      }
      description={
        restoring
          ? t("projects:restoreDescription")
          : t("projects:deleteDescription")
      }
      confirmLabel={restoring ? t("projects:restore") : t("projects:delete")}
      destructive={!restoring}
      onConfirm={async () => {
        setError(undefined);
        try {
          await confirm();
        } catch (error) {
          const failure = visibleError(error);
          if (failure?.code === "network" || failure?.code === "unexpected")
            changed();
          setError(failure?.message);
          return false;
        }
      }}
    >
      {!restoring && (
        <button
          type="button"
          disabled={exporting}
          onClick={() => void exportBundle()}
        >
          {exporting ? t("projects:exporting") : t("projects:exportFirst")}
        </button>
      )}
      {error && <Notice tone="warning">{error}</Notice>}
    </ConfirmDialog>
  );
}
