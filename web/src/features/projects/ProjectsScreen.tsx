import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";
import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { Pagination, SelectionList } from "../../shared/Collection";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import { EmptyState, ErrorState } from "../../shared/RegionStates";
import { AccountPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import { forgetProject, projectPath } from "../../shell/last-project";
import { useSignedInUser } from "../../shell/user-context";
import { visibleError } from "./form";
import { writingLanguageName } from "./languages";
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
  focusWhenEmpty,
}: {
  deleted?: boolean;
  actions: (project: ListedProject) => ReactNode;
  empty: ReactNode;
  onOpen?: (id: string) => void;
  focusWhenEmpty?: () => HTMLElement | null;
  frame?: (
    content: ReactNode,
    view: {
      withHeading: boolean;
      pending: boolean;
      compact: boolean;
      paging?: ReactNode;
    },
  ) => ReactNode;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [page, setPage] = useState(1);
  const region = useRef<HTMLDivElement>(null);
  const retrying = useRef(false);
  const list = useQuery({
    queryKey: projectListKeys.page(deleted, page),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects", {
          params: {
            query: {
              deleted,
              newest_first: !deleted,
              offset: (page - 1) * pageSize,
              limit: pageSize + 1,
            },
          },
          signal,
        })
      ).data ?? [],
    placeholderData: keepPreviousData,
  });
  useLayoutEffect(() => {
    if (!retrying.current || list.isFetching) return;
    retrying.current = false;
    if (document.activeElement === document.body)
      (region.current ?? focusWhenEmpty?.())?.focus();
  }, [list.isFetching, focusWhenEmpty]);
  useEffect(() => {
    if (page > 1 && list.data?.length === 0 && !list.isPlaceholderData) {
      setPage(page - 1);
    }
  }, [list.data, list.isPlaceholderData, page]);

  const date = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" });
  const rows = (list.data ?? []).slice(0, pageSize).map((project) => {
    const when =
      deleted && "deleted_at" in project
        ? project.deleted_at
        : project.updated_at;
    return {
      id: project.id,
      title: project.name,
      language: project.writing_language,
      stamp: Array.from(project.name.trim())[0]?.toLocaleUpperCase(),
      description: writingLanguageName(
        t,
        i18n.language,
        project.writing_language,
      ),
      time: (
        <time dateTime={when}>
          {deleted
            ? t("projects:deletedAt", { date: date.format(new Date(when)) })
            : t("projects:updatedAt", { date: date.format(new Date(when)) })}
        </time>
      ),
      actions: actions(project),
    };
  });
  const hasNext = (list.data?.length ?? 0) > pageSize;
  const compact = page > 1 || hasNext || rows.length === pageSize;
  function turn(change: number) {
    if (!list.isPlaceholderData) setPage((current) => current + change);
  }

  const failure = list.error && visibleError(list.error);
  const paging =
    page > 1 || hasNext
      ? {
          page,
          onPrevious: page > 1 ? () => turn(-1) : undefined,
          onNext: hasNext ? () => turn(1) : undefined,
        }
      : undefined;
  const content = (
    <div
      ref={region}
      tabIndex={-1}
      role="region"
      aria-label={deleted ? t("projects:trash") : t("projects:title")}
    >
      {failure && (
        <div className={styles.loadRegion}>
          <ErrorState
            heading="h2"
            message={failure.message}
            retry={() => {
              retrying.current = true;
              region.current?.focus();
              void list.refetch();
            }}
          />
        </div>
      )}
      {(!failure || list.data) && (
        <SelectionList
          label={deleted ? t("projects:trash") : t("projects:activeList")}
          rows={rows}
          onSelect={onOpen}
          density={compact ? "compact" : "regular"}
          layout="project"
          state={
            list.isPending
              ? "loading"
              : list.isFetching
                ? "refreshing"
                : "ready"
          }
          empty={failure ? undefined : empty}
          paging={frame ? undefined : paging}
        />
      )}
    </div>
  );
  const withHeading = list.isPending || rows.length > 0 || Boolean(failure);
  return frame
    ? frame(withHeading ? content : null, {
        withHeading,
        pending: list.isPending,
        compact,
        paging: paging && <Pagination {...paging} quiet />,
      })
    : content;
}

export function ProjectsScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const user = useSignedInUser();
  const navigate = useNavigate();
  const location = useLocation();
  const scope = useRef("");
  useLayoutEffect(() => {
    scope.current = location.key;
    return () => {
      scope.current = "";
    };
  }, [location.key]);
  const [action, setAction] = useState<Action>();
  const [showDeleted, setShowDeleted] = useState(false);
  const [receipt, setReceipt] = useState<string>();
  const deletedId = useId();
  const focusTarget = useRef<HTMLButtonElement>(null);
  const replaceFocus = useRef(false);
  function restoreFocus() {
    if (!replaceFocus.current) return null;
    replaceFocus.current = false;
    return focusTarget.current;
  }

  function close() {
    setAction(undefined);
  }
  function changed() {
    return cache.invalidateQueries({ queryKey: projectListKeys.all });
  }
  function open(id: string) {
    void navigate(projectPath(id));
  }

  async function save(input: ProjectInput) {
    if (!action) return;
    const start = scope.current;
    try {
      if (action.kind === "create") {
        const { data } = await api.POST("/api/projects", { body: input });
        void changed();
        if (scope.current !== start) return;
        close();
        if (data) open(data.id);
      } else if (action.kind === "rename") {
        await api.PATCH("/api/projects/{identifier}", {
          params: { path: { identifier: action.project.id } },
          body: { name: input.name },
        });
        void changed();
        void cache.invalidateQueries({
          queryKey: projectListKeys.project(action.project.id),
        });
        close();
        setReceipt(t("patterns:saved"));
      }
    } catch (error) {
      const failure = visibleError(error);
      if (
        failure &&
        ["network", "unexpected", "not_found"].includes(failure.code)
      ) {
        if (failure.code === "not_found" && action.kind === "rename") {
          replaceFocus.current = true;
          forgetProject(user.id, action.project.id);
        }
        await changed();
        if (action.kind === "rename")
          void cache.invalidateQueries({
            queryKey: projectListKeys.project(action.project.id),
          });
      }
      if (failure?.code === "not_found" && action.kind === "rename")
        throw new ApiError(
          failure.status,
          failure.code,
          t("projects:alreadyDeleted"),
        );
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
    replaceFocus.current = true;
    await changed();
    void cache.invalidateQueries({
      queryKey: projectListKeys.project(project.id),
    });
    close();
    setReceipt(restore ? t("projects:restored") : t("projects:removed"));
  }

  function startAction(next: Action) {
    setReceipt(undefined);
    setAction(next);
  }

  const starts = (
    <div className={styles.rowActions}>
      <button type="button" onClick={() => startAction({ kind: "import" })}>
        {t("projects:import")}
      </button>
      <PrimaryAction onClick={() => startAction({ kind: "create" })}>
        <span aria-hidden="true">＋ </span>
        {t("projects:create")}
      </PrimaryAction>
    </div>
  );
  const saved = receipt && (
    <p className={styles.receipt} role="status">
      <span aria-hidden="true">✓ </span>
      {receipt}
    </p>
  );
  function deletedProjects(paging?: ReactNode) {
    return (
      <section>
        <div className={styles.listFooter}>
          <QuietAction
            ref={focusTarget}
            aria-controls={deletedId}
            aria-expanded={showDeleted}
            onClick={() => setShowDeleted((open) => !open)}
          >
            {t("projects:trash")}
          </QuietAction>
          {paging}
        </div>
        <div id={deletedId}>
          {showDeleted && (
            <ProjectList
              deleted
              empty={<p>{t("projects:trashEmpty")}</p>}
              actions={(project) => (
                <QuietAction
                  aria-label={t("projects:restoreNamed", {
                    name: project.name,
                  })}
                  onClick={() => startAction({ kind: "restore", project })}
                >
                  {t("projects:restore")}
                </QuietAction>
              )}
            />
          )}
        </div>
      </section>
    );
  }

  return (
    <div className={styles.list}>
      <ProjectList
        onOpen={open}
        focusWhenEmpty={() => focusTarget.current}
        empty={null}
        frame={(list, { withHeading, pending, paging, compact }) => (
          <AccountPage
            title={withHeading ? t("projects:title") : undefined}
            actions={withHeading && !pending ? starts : undefined}
            compact={compact && withHeading}
          >
            {withHeading ? (
              <>
                {list}
                {saved}
                {deletedProjects(paging)}
              </>
            ) : (
              <EmptyState
                illustrated
                standalone
                title={t("projects:title")}
                description={t("projects:empty.description")}
                actions={starts}
                afterActions={
                  <>
                    {saved}
                    {deletedProjects()}
                  </>
                }
              />
            )}
          </AccountPage>
        )}
        actions={(project) => (
          <div className={styles.rowActions}>
            <QuietAction
              aria-label={t("projects:renameNamed", { name: project.name })}
              onClick={() => startAction({ kind: "rename", project })}
            >
              {t("projects:renameAction")}
            </QuietAction>
            <QuietAction
              destructive
              aria-label={t("projects:deleteNamed", { name: project.name })}
              onClick={() => startAction({ kind: "delete", project })}
            >
              {t("projects:deleteAction")}
            </QuietAction>
          </div>
        )}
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
          restoreFocus={restoreFocus}
        />
      )}
      {action?.kind === "import" && (
        <ProjectImportDialog
          close={close}
          changed={() => void changed()}
          restoreFocus={restoreFocus}
          onImported={() => {
            replaceFocus.current = true;
          }}
        />
      )}
      {(action?.kind === "delete" || action?.kind === "restore") && (
        <ProjectDeletionDialog
          project={action.project}
          restoring={action.kind === "restore"}
          close={close}
          changed={() => void changed()}
          restoreFocus={restoreFocus}
          onMissing={async () => {
            replaceFocus.current = true;
            if (action.kind === "delete")
              forgetProject(user.id, action.project.id);
            await changed();
          }}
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
  restoreFocus,
  onMissing,
}: {
  project: Project;
  restoring: boolean;
  close: () => void;
  changed: () => void;
  confirm: () => Promise<void>;
  restoreFocus: () => HTMLElement | null;
  onMissing: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const exportNote = useId();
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
      restoreFocus={restoreFocus}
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
          if (failure?.code === "not_found") {
            await onMissing();
            setError(
              restoring
                ? t("projects:alreadyRestored")
                : t("projects:alreadyDeleted"),
            );
          } else setError(failure?.message);
          return false;
        }
      }}
      beforeConfirm={
        !restoring && (
          <QuietAction
            aria-describedby={exportNote}
            aria-disabled={exporting || undefined}
            onClick={() => void exportBundle()}
          >
            {exporting ? t("projects:exporting") : t("projects:exportFirst")}
          </QuietAction>
        )
      }
    >
      {!restoring && (
        <p id={exportNote} className={styles.exportNote}>
          {t("projects:exportExclusions")}
        </p>
      )}
      {error && <Notice tone="warning">{error}</Notice>}
    </ConfirmDialog>
  );
}
