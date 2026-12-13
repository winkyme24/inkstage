import {
  cacheVersionedRecord,
  keepNewestRevision,
} from "../../shared/record-cache";
import { QuietAction } from "../../shared/Actions";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useActionFocus } from "../../shared/useActionFocus";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { ApiError } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { useProject } from "../../shell/project-context";
import { useSignedInUser } from "../../shell/user-context";
import { Pagination } from "../../shared/Collection";
import { ConfirmDialog } from "../../shared/Dialog";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { getDraftStore } from "../../shared/draft-store";
import { CardEditor } from "./CardEditor";
import { CardHistory } from "./CardHistory";
import {
  blankCard,
  cardResource,
  failureMessage,
  isPlaceCycle,
  kinds,
  loadCard,
  newCard,
  pageSize,
  pathFor,
} from "./card-data";
import type { Card, DeletedCard, Kind } from "./card-data";
import { cardKeys } from "./keys";
import styles from "./Cards.module.css";

function dates(locale: string) {
  return new Intl.DateTimeFormat(locale, { month: "short", day: "numeric" });
}

function KindGroup({
  project,
  kind,
  search,
  selected,
  choose,
  initialOpen,
}: {
  project: string;
  kind: Kind;
  search: string;
  selected?: string;
  choose: (id: string) => void;
  initialOpen: boolean;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [opened, setOpened] = useState(initialOpen);
  const [closedSearch, setClosedSearch] = useState<string>();
  const [paging, setPaging] = useState({ search: "", page: 0 });
  const open = search ? closedSearch !== search : opened;
  const page = paging.search === search ? paging.page : 0;
  const result = useQuery({
    queryKey: cardKeys.list(project, kind, search, page),
    enabled: open,
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/entities", {
          params: {
            path: { project_id: project },
            query: {
              kind,
              q: search || undefined,
              limit: pageSize + 1,
              offset: page * pageSize,
            },
          },
          signal,
        })
      ).data ?? [],
  });
  const title = t(`common:codes.EntityKind.${kind}`);
  return (
    <div>
      <button
        className={styles.kindToggle}
        type="button"
        aria-expanded={open}
        onClick={() => {
          if (search) setClosedSearch(open ? search : undefined);
          else setOpened(!opened);
        }}
      >
        <span aria-hidden="true">{open ? "⌄" : "›"}</span>
        {title}
      </button>
      {open &&
        (result.isPending ? (
          <LoadingState />
        ) : result.isError ? (
          <ErrorState
            heading="h3"
            message={failureMessage(result.error, t("cards:requestFailed"))}
            retry={() => void result.refetch()}
          />
        ) : (
          <>
            <ul className={styles.rows} role="list">
              {result.data.slice(0, pageSize).map((card) => {
                const query = search.toLocaleLowerCase();
                const alias =
                  query &&
                  "aliases" in card &&
                  !card.name.toLocaleLowerCase().includes(query)
                    ? card.aliases.find((name) =>
                        name.toLocaleLowerCase().includes(query),
                      )
                    : undefined;
                return (
                  <li key={card.id}>
                    <button
                      className={styles.row}
                      type="button"
                      aria-current={card.id === selected ? "true" : undefined}
                      onClick={() => choose(card.id)}
                    >
                      {card.id === selected && (
                        <span aria-hidden="true">›</span>
                      )}
                      <span>{card.name}</span>
                      {alias && (
                        <span className={styles.mutedAlias}>{alias}</span>
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
            {!result.data.length && search && (
              <p className={styles.muted}>{t("cards:noMatches")}</p>
            )}
            {(page > 0 || result.data.length > pageSize) && (
              <Pagination
                page={page + 1}
                onPrevious={
                  page ? () => setPaging({ search, page: page - 1 }) : undefined
                }
                onNext={
                  result.data.length > pageSize
                    ? () => setPaging({ search, page: page + 1 })
                    : undefined
                }
              />
            )}
          </>
        ))}
    </div>
  );
}

type Action =
  | { kind: "delete"; card: Card }
  | { kind: "restore"; card: Pick<DeletedCard, "id" | "name" | "revision"> }
  | { kind: "revision"; card: Card; revision: number };

export function Cards() {
  const { t, i18n } = useTranslation();
  const project = useProject();
  const user = useSignedInUser();
  const api = useApi();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { card: id } = useParams();
  const openedCard = useRef(id);
  openedCard.current = id;
  const view = params.get("view");
  const history = view === "history" && Boolean(id && id !== newCard);
  const trash = view === "trash";
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const [composing, setComposing] = useState(false);
  const [trashPage, setTrashPage] = useState(0);
  const [action, setAction] = useState<Action>();
  const [deletedReceipt, setDeletedReceipt] = useState<Card>();
  const [actionError, setActionError] = useState("");
  const [actionStale, setActionStale] = useState(false);
  const [busy, setBusy] = useState(false);
  const [navigationError, setNavigationError] = useState(false);
  const [hasNewDraft, setHasNewDraft] = useState(false);
  const workspace = useRef<HTMLDivElement>(null);
  const actionFocus = useActionFocus();
  const restoreButton = useRef<HTMLButtonElement>(null);
  const deletedSuccessfully = useRef(false);
  const scroller = useRef<HTMLDivElement>(null);
  const restoreScroll = useRef(0);
  const base = `/p/${project.id}/cards`;
  const store = useQuery({
    queryKey: ["cards-draft-store"],
    queryFn: getDraftStore,
    staleTime: Infinity,
  });
  const scope = useMemo(
    () => ({
      accountId: user.id,
      projectId: project.id,
      resource: cardResource,
      resourceId: id ?? "",
    }),
    [user.id, project.id, id],
  );
  const blank = useMemo(() => blankCard(project.id), [project.id]);
  useEffect(() => {
    const drafts = store.data;
    if (!drafts) return;
    const newScope = { ...scope, resourceId: newCard };
    function refresh() {
      setHasNewDraft(
        Boolean(drafts?.list(newScope.accountId, newScope).length),
      );
    }
    refresh();
    const unsubscribe = drafts.subscribe(refresh, newScope);
    window.addEventListener("storage", refresh);
    return () => {
      unsubscribe();
      window.removeEventListener("storage", refresh);
    };
  }, [scope, store.data]);
  const detail = useQuery({
    queryKey: cardKeys.detail(project.id, id ?? ""),
    structuralSharing: keepNewestRevision,
    queryFn: ({ signal }) => loadCard(api, project.id, id ?? "", signal),
    enabled: Boolean(id && id !== newCard && !trash),
  });
  const deleted = useQuery({
    queryKey: cardKeys.deleted(project.id, trashPage),
    queryFn: async ({ signal }) =>
      (
        (
          await api.GET("/api/projects/{project_id}/entities", {
            params: {
              path: { project_id: project.id },
              query: {
                deleted: true,
                limit: pageSize + 1,
                offset: trashPage * pageSize,
              },
            },
            signal,
          })
        ).data ?? []
      ).filter((row) => "deleted_at" in row),
    enabled: trash,
  });

  useEffect(() => {
    if (composing) return;
    const timeout = window.setTimeout(() => setSearch(input.trim()), 180);
    return () => window.clearTimeout(timeout);
  }, [input, composing]);
  useEffect(() => {
    if (!history && !trash && scroller.current)
      scroller.current.scrollTop = restoreScroll.current;
  }, [history, trash]);

  function safe() {
    if (
      store.data
        ?.list(user.id, scope)
        .some(
          (draft) =>
            draft.tabId === store.data?.tabId && !store.data.isStored(draft),
        )
    ) {
      setNavigationError(true);
      return false;
    }
    setNavigationError(false);
    return true;
  }

  function choose(next?: string) {
    if (!safe()) return;
    void navigate(next ? `${base}/${next}` : base);
  }

  function open(next: Action) {
    deletedSuccessfully.current = false;
    setActionError("");
    setActionStale(false);
    setAction(next);
  }

  async function confirm() {
    if (!action || actionStale) return false;
    setBusy(true);
    setActionError("");
    try {
      const path = pathFor(project.id, action.card.id);
      if (action.kind === "delete") {
        await api.DELETE("/api/projects/{project_id}/entities/{entity_id}", {
          params: { path, query: { revision: action.card.revision } },
        });
        deletedSuccessfully.current = true;
        setDeletedReceipt(action.card);
        void navigate(base);
      } else if (action.kind === "restore") {
        await api.POST(
          "/api/projects/{project_id}/entities/{entity_id}/restore",
          { params: { path, query: { revision: action.card.revision } } },
        );
        if (deletedReceipt?.id === action.card.id) setDeletedReceipt(undefined);
      } else {
        const { data } = await api.POST(
          "/api/projects/{project_id}/entities/{entity_id}/revisions/{revision}/restore",
          {
            params: { path: { ...path, revision: action.revision } },
            body: { revision: action.card.revision },
          },
        );
        if (
          !data ||
          data.id !== action.card.id ||
          !Number.isInteger(data.revision)
        )
          throw new Error("Missing restored revision.");
        cacheVersionedRecord(
          queryClient,
          cardKeys.detail(project.id, action.card.id),
          data,
        );
        setParams({});
      }
      setAction(undefined);
      void queryClient.invalidateQueries({
        queryKey: cardKeys.all(project.id),
      });
      void queryClient.invalidateQueries({
        queryKey: cardKeys.trash(project.id),
      });
    } catch (failure) {
      setActionError(
        isPlaceCycle(failure)
          ? t("cards:restorePlaceCycle")
          : failureMessage(failure, t("cards:requestFailed")),
      );
      if (failure instanceof ApiError && failure.code === "revision_conflict")
        setActionStale(true);
      if (
        (failure instanceof ApiError &&
          ["revision_conflict", "network", "unexpected"].includes(
            failure.code,
          )) ||
        !(failure instanceof ApiError)
      ) {
        void queryClient.invalidateQueries({
          queryKey: cardKeys.all(project.id),
        });
        void queryClient.invalidateQueries({
          queryKey: cardKeys.trash(project.id),
        });
      }
      return false;
    } finally {
      setBusy(false);
    }
  }

  const selected = id === newCard ? blank : detail.data;
  const visibleCard = trash ? undefined : selected?.id;
  useEffect(() => {
    if (!id && !action && deletedReceipt && deletedSuccessfully.current)
      restoreButton.current?.focus();
  }, [id, action, deletedReceipt]);
  useEffect(() => {
    if (
      !visibleCard ||
      !workspace.current ||
      !window.matchMedia?.("(max-width: 1050px)").matches
    )
      return;
    const header = workspace.current.closest("main")?.previousElementSibling;
    if (header?.tagName === "HEADER") {
      workspace.current.style.setProperty(
        "--card-header-height",
        `${header.getBoundingClientRect().height}px`,
      );
    }
    workspace.current.scrollIntoView?.({ block: "start" });
    if (!workspace.current.contains(document.activeElement))
      workspace.current.focus({ preventScroll: true });
  }, [visibleCard, history]);
  const revision = Number(params.get("revision")) || undefined;
  const date = dates(i18n.language);
  return (
    <div className={styles.layout}>
      <aside className={styles.sidebar}>
        <div hidden={history} className={styles.listArea}>
          <h2>{t("cards:navigation")}</h2>
          <input
            className={styles.search}
            type="search"
            aria-label={t("cards:search")}
            placeholder={t("cards:search")}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onCompositionStart={() => setComposing(true)}
            onCompositionEnd={() => setComposing(false)}
          />
          <div
            className={styles.groups}
            ref={scroller}
            onScroll={(event) => {
              if (!trash && !history)
                restoreScroll.current = event.currentTarget.scrollTop;
            }}
          >
            {kinds.map((kind, index) => (
              <KindGroup
                key={kind}
                project={project.id}
                kind={kind}
                search={search}
                selected={trash ? undefined : id}
                choose={choose}
                initialOpen={index < 3}
              />
            ))}
          </div>
          <div className={styles.sideActions}>
            <button
              type="button"
              className={styles.create}
              onClick={() => choose(newCard)}
            >
              {hasNewDraft ? t("cards:newCardDraft") : t("cards:addCard")}
            </button>
            <QuietAction
              type="button"
              aria-current={trash ? "page" : undefined}
              onClick={() => {
                if (safe()) {
                  setTrashPage(0);
                  setParams(trash ? {} : { view: "trash" });
                }
              }}
            >
              {t("cards:trash")}
            </QuietAction>
          </div>
        </div>
        {history && selected && (
          <CardHistory
            project={project.id}
            card={selected}
            revision={revision}
            select={(value) =>
              setParams({ view: "history", revision: String(value) })
            }
            sidebar
          />
        )}
      </aside>
      <div className={styles.workspace} ref={workspace} tabIndex={-1}>
        {!trash && !id && deletedReceipt && (
          <Notice
            action={
              <QuietAction
                ref={restoreButton}
                onClick={() => open({ kind: "restore", card: deletedReceipt })}
              >
                {t("cards:restore")}
              </QuietAction>
            }
          >
            <span role="status">{t("cards:deletedReceipt")}</span>
          </Notice>
        )}
        {navigationError && (
          <Notice tone="warning">{t("cards:draftNotStored")}</Notice>
        )}
        {trash ? (
          <>
            <header className={styles.heading}>
              <h1>{t("cards:trash")}</h1>
            </header>
            {deleted.isPending ? (
              <LoadingState />
            ) : deleted.isError ? (
              <ErrorState
                heading="h2"
                message={failureMessage(
                  deleted.error,
                  t("cards:requestFailed"),
                )}
                retry={() => void deleted.refetch()}
              />
            ) : !deleted.data.length ? (
              <EmptyState
                heading="h2"
                title={t("cards:emptyTrash")}
                description={t("cards:emptyTrashHelp")}
              />
            ) : (
              <ul className={styles.trashRows} role="list">
                {deleted.data.slice(0, pageSize).map((card) => (
                  <li key={card.id}>
                    <strong lang={project.writing_language}>{card.name}</strong>
                    <time dateTime={card.deleted_at}>
                      {date.format(new Date(card.deleted_at))}
                    </time>
                    <QuietAction
                      type="button"
                      onClick={() => open({ kind: "restore", card })}
                    >
                      {t("cards:restore")}
                    </QuietAction>
                  </li>
                ))}
              </ul>
            )}
            {(trashPage > 0 || (deleted.data?.length ?? 0) > pageSize) && (
              <Pagination
                page={trashPage + 1}
                onPrevious={
                  trashPage ? () => setTrashPage(trashPage - 1) : undefined
                }
                onNext={
                  (deleted.data?.length ?? 0) > pageSize
                    ? () => setTrashPage(trashPage + 1)
                    : undefined
                }
              />
            )}
          </>
        ) : id && (!selected || !store.data) ? (
          detail.isError || store.isError ? (
            <ErrorState
              message={failureMessage(
                detail.error ?? store.error,
                t("cards:requestFailed"),
              )}
              retry={() => {
                if (id !== newCard) void detail.refetch();
                if (!store.data) void store.refetch();
              }}
            >
              {detail.error instanceof ApiError &&
                detail.error.status === 404 &&
                Boolean(store.data?.list(user.id, scope).length) && (
                  <Notice>{t("cards:restoreBringsDraft")}</Notice>
                )}
              <QuietAction type="button" onClick={() => choose()}>
                {t("cards:backToCards")}
              </QuietAction>
            </ErrorState>
          ) : (
            <LoadingState />
          )
        ) : selected && store.data ? (
          history ? (
            <CardHistory
              project={project.id}
              card={selected}
              revision={revision}
              language={project.writing_language}
              back={() => setParams({})}
              restore={(version) =>
                open({ kind: "revision", card: selected, revision: version })
              }
            />
          ) : (
            <CardEditor
              key={selected.id}
              card={selected}
              store={store.data}
              language={project.writing_language}
              scope={scope}
              onSaved={(saved) => {
                if (selected.id === newCard && openedCard.current === newCard) {
                  actionFocus.request(() =>
                    workspace.current?.querySelector<HTMLElement>(
                      `[data-card-heading="${saved.id}"]`,
                    ),
                  );
                  void navigate(`${base}/${saved.id}`, { replace: true });
                }
              }}
              onHistory={() => {
                if (safe()) setParams({ view: "history" });
              }}
              onDelete={(card) => open({ kind: "delete", card })}
            />
          )
        ) : (
          <EmptyState
            title={t("cards:selectCard")}
            description={t("cards:selectCardHelp")}
            actions={
              <button type="button" onClick={() => choose(newCard)}>
                {hasNewDraft ? t("cards:newCardDraft") : t("cards:addCard")}
              </button>
            }
          />
        )}
      </div>
      {action && (
        <ConfirmDialog
          open
          busy={busy}
          restoreFocus={() =>
            deletedSuccessfully.current ? restoreButton.current : undefined
          }
          onOpenChange={(value) => {
            if (!value) setAction(undefined);
          }}
          title={
            action.kind === "delete"
              ? t("cards:confirmDeleteTitle")
              : action.kind === "revision"
                ? t("cards:confirmVersionTitle", {
                    name: action.card.name,
                    revision: action.revision,
                  })
                : t("cards:confirmRestoreTitle", { name: action.card.name })
          }
          description={
            action.kind === "revision"
              ? t("cards:confirmVersionDetail")
              : action.kind === "restore"
                ? t("cards:confirmRestoreDetail")
                : undefined
          }
          confirmLabel={
            action.kind === "delete"
              ? t("cards:delete")
              : action.kind === "revision"
                ? t("cards:restoreVersion")
                : t("cards:restore")
          }
          destructive={action.kind === "delete"}
          onConfirm={confirm}
        >
          {action.kind === "delete" && (
            <Notice tone="warning">{t("cards:confirmDeleteDetail")}</Notice>
          )}
          {action.kind === "revision" &&
          store.data?.list(user.id, scope).length ? (
            <Notice>{t("cards:retainedDraft")}</Notice>
          ) : null}
          {actionStale ? (
            <Notice tone="warning">
              {action.kind === "restore"
                ? t("cards:reviewTrash")
                : t("cards:confirmAfterReview")}
            </Notice>
          ) : (
            actionError && <Notice tone="warning">{actionError}</Notice>
          )}
        </ConfirmDialog>
      )}
    </div>
  );
}
