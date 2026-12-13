import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { MouseEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import type { components } from "../../api/schema";
import { Pagination } from "../../shared/Collection";
import { QuietAction } from "../../shared/Actions";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { ProjectPage } from "../../shared/ScreenLayout";
import { useApi } from "../../shell/api-context";
import {
  registerNavigation,
  registerProjectHeaderAction,
} from "../../shell/navigation";
import { useProject } from "../../shell/project-context";
import { registerShellRoute } from "../../shell/routes";
import { ConvertIdea } from "./ConvertIdea";
import { IdeaEdit } from "./IdeaEdit";
import { DeletedIdeaRow, IdeaRow } from "./IdeaRows";
import { HeaderIdeaCapture, QuickCapture } from "./QuickCapture";
import { ideaPath, pageSize, visibleFailure } from "./idea-helpers";
import type { Idea } from "./idea-helpers";
import type { IdeaFilters } from "./keys";
import { ideasKey } from "./keys";
import styles from "./Ideas.module.css";

const statuses = ["loose", "discarded", "all"] as const;
const defaultFilters: IdeaFilters = { status: "loose", tag: "", q: "" };

function IdeaFiltersPanel({
  filters,
  change,
  trashed,
}: {
  filters: IdeaFilters;
  change: (filters: IdeaFilters) => void;
  trashed: boolean;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const path = ideaPath(id);
  const navigate = useNavigate();
  const tagCountId = useId();
  const [search, setSearch] = useState(filters.q);
  const [composing, setComposing] = useState(false);
  useEffect(() => {
    if (composing || search === filters.q) return;
    const timer = window.setTimeout(
      () => change({ ...filters, q: search }),
      250,
    );
    return () => window.clearTimeout(timer);
  }, [change, composing, filters, search]);
  const tags = useQuery({
    queryKey: ideasKey.tags(id),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/ideas/tags", {
          params: { path: { project_id: id } },
          signal,
        })
      ).data,
    enabled: !trashed,
  });
  const failure = visibleFailure(tags.error);
  const number = new Intl.NumberFormat(i18n.resolvedLanguage ?? i18n.language);
  return (
    <div className={styles.filters}>
      <h2>{t("ideas:title")}</h2>
      {!trashed && (
        <div
          onCompositionStart={() => setComposing(true)}
          onCompositionEnd={() => setComposing(false)}
        >
          <input
            type="search"
            aria-label={t("ideas:search")}
            placeholder={t("ideas:search")}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
      )}
      <nav className={styles.views} aria-label={t("ideas:view")}>
        {statuses.map((status) => (
          <button
            key={status}
            type="button"
            aria-pressed={!trashed && filters.status === status}
            onClick={() => {
              change({ ...filters, status });
              if (trashed) void navigate(path);
            }}
          >
            {!trashed && filters.status === status && (
              <span aria-hidden="true">›</span>
            )}
            {status === "loose"
              ? t("ideas:keptStatus")
              : status === "discarded"
                ? t("ideas:discardedStatus")
                : t("ideas:allStatus")}
          </button>
        ))}
        <Link
          to={`${path}?view=trash`}
          aria-current={trashed ? "page" : undefined}
        >
          {trashed && <span aria-hidden="true">›</span>}
          {t("ideas:recentlyDeleted")}
        </Link>
      </nav>
      {!trashed && (
        <>
          <h2 className={styles.tagHeading}>{t("ideas:tags")}</h2>
          {filters.tag && (
            <QuietAction onClick={() => change({ ...filters, tag: "" })}>
              {t("ideas:clearTag")}
            </QuietAction>
          )}
          <p className={styles.note}>{t("ideas:tagCounts")}</p>
        </>
      )}
      {!trashed &&
        (failure ? (
          <ErrorState
            heading="h3"
            message={failure.message}
            retry={() => void tags.refetch()}
          />
        ) : (
          <section
            aria-label={t("ideas:tags")}
            aria-busy={tags.isFetching || undefined}
          >
            {tags.isPending ? (
              <LoadingState />
            ) : tags.data?.length ? (
              <ul className={styles.tagFilters} role="list">
                {tags.data.map(({ tag, count }, index) => (
                  <li key={tag}>
                    <QuietAction
                      aria-label={tag}
                      aria-describedby={`${tagCountId}-${index}`}
                      aria-pressed={filters.tag === tag}
                      lang={language}
                      onClick={() =>
                        change({
                          ...filters,
                          tag: filters.tag === tag ? "" : tag,
                        })
                      }
                    >
                      {tag}{" "}
                      <span id={`${tagCountId}-${index}`}>
                        {number.format(count)}
                      </span>
                    </QuietAction>
                  </li>
                ))}
              </ul>
            ) : (
              <p className={styles.note}>{t("ideas:noTags")}</p>
            )}
          </section>
        ))}
    </div>
  );
}

function IdeaCollection({
  filters,
  trashed,
  offset,
  setOffset,
  convert,
  conversions,
  receipt,
}: {
  filters: IdeaFilters;
  trashed: boolean;
  offset: number;
  setOffset: (offset: number) => void;
  convert: (idea: Idea) => void;
  conversions: ReadonlyMap<string, Idea>;
  receipt: (message: string) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const { id } = useProject();
  const region = useRef<HTMLElement>(null);
  const [afterRemoval, setAfterRemoval] = useState<{
    id: string;
    index: number;
    updatedAt: number;
  }>();
  const lastClick = useRef<{
    action: string;
    x: number;
    y: number;
    time: number;
  }>(undefined);
  function allowAction(action: string, event: MouseEvent) {
    if (event.detail === 0) return true;
    if (event.detail > 1) return false;
    const { clientX: x, clientY: y } = event;
    const time = event.timeStamp;
    const last = lastClick.current;
    if (
      last?.action === action &&
      last.x === x &&
      last.y === y &&
      time - last.time < 500
    )
      return false;
    lastClick.current = { action, x, y, time };
    return true;
  }
  const query = useQuery({
    queryKey: trashed
      ? ideasKey.trash(id, offset)
      : ideasKey.list(id, filters, offset),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/ideas", {
          params: {
            path: { project_id: id },
            query: trashed
              ? { deleted: true, offset, limit: pageSize + 1 }
              : {
                  status: filters.status,
                  q: filters.q,
                  tag: filters.tag ? [filters.tag] : undefined,
                  offset,
                  limit: pageSize + 1,
                },
          },
          signal,
        })
      ).data,
    placeholderData: keepPreviousData,
  });
  const lastData = useRef(query.data);
  useEffect(() => {
    if (query.data) lastData.current = query.data;
  }, [query.data]);
  const data = query.data ?? lastData.current;
  useLayoutEffect(() => {
    if (
      !afterRemoval ||
      query.isFetching ||
      !data ||
      query.dataUpdatedAt <= afterRemoval.updatedAt
    )
      return;
    setAfterRemoval(undefined);
    if (data.slice(0, pageSize).some(({ id }) => id === afterRemoval.id))
      return;
    if (
      document.activeElement !== document.body &&
      !region.current?.contains(document.activeElement)
    )
      return;
    const rows = region.current?.querySelectorAll("[data-idea-row]");
    const row = rows?.[Math.min(afterRemoval.index, rows.length - 1)];
    (
      row?.querySelector<HTMLElement>("a[href], button:enabled") ??
      region.current
    )?.focus();
  }, [afterRemoval, data, query.dataUpdatedAt, query.isFetching]);
  const failure = visibleFailure(query.error);
  const error = failure && (
    <ErrorState
      heading="h2"
      message={failure.message}
      retry={() => void query.refetch()}
    />
  );
  if (!data) return error || <LoadingState />;
  const entries = data.slice(0, pageSize);
  const unfiltered =
    !trashed && filters.status === "loose" && !filters.tag && !filters.q;
  const deleted = entries.filter(
    (idea): idea is components["schemas"]["DeletedIdeaOutput"] =>
      "deleted_at" in idea,
  );
  function announceChange(message: string, changedId: string) {
    const index = entries.findIndex(({ id }) => id === changedId);
    if (index >= 0)
      setAfterRemoval({ id: changedId, index, updatedAt: query.dataUpdatedAt });
    receipt(message);
  }
  return (
    <section
      ref={region}
      tabIndex={-1}
      aria-label={trashed ? t("ideas:recentlyDeleted") : t("ideas:results")}
      aria-busy={query.isFetching || undefined}
    >
      {error}
      {entries.length ? (
        <ul className={styles.ideas} role="list">
          {trashed
            ? deleted.map((idea) => (
                <DeletedIdeaRow
                  key={idea.id}
                  idea={idea}
                  receipt={announceChange}
                  allowAction={allowAction}
                />
              ))
            : entries.map((idea) => (
                <IdeaRow
                  key={idea.id}
                  idea={idea}
                  convert={() => convert(idea)}
                  resuming={conversions.has(idea.id)}
                  receipt={announceChange}
                  allowAction={allowAction}
                />
              ))}
        </ul>
      ) : (
        <EmptyState
          heading="h2"
          title={
            trashed
              ? t("ideas:trashEmpty")
              : unfiltered
                ? t("ideas:poolEmpty")
                : t("ideas:listEmpty")
          }
          description={
            trashed
              ? t("ideas:trashEmptyHelp")
              : unfiltered
                ? t("ideas:poolEmptyHelp")
                : t("ideas:listEmptyHelp")
          }
        />
      )}
      {(offset > 0 || data.length > pageSize) && (
        <Pagination
          page={offset / pageSize + 1}
          onPrevious={
            offset > 0 ? () => setOffset(offset - pageSize) : undefined
          }
          onNext={
            data.length > pageSize
              ? () => setOffset(offset + pageSize)
              : undefined
          }
        />
      )}
    </section>
  );
}

function IdeasPage() {
  const { id } = useProject();
  return <IdeaWorkspace key={id} />;
}

type IdeaView = {
  filters: IdeaFilters;
  ideasOffset: number;
  trashOffset: number;
};

function IdeaWorkspace() {
  const { t } = useTranslation();
  const { id } = useProject();
  const cache = useQueryClient();
  const [previousView] = useState(() =>
    cache.getQueryData<IdeaView>(ideasKey.view(id)),
  );
  const [search] = useSearchParams();
  const { idea } = useParams();
  const navigate = useNavigate();
  const trashed = search.get("view") === "trash";
  const [filters, setFilters] = useState(
    previousView?.filters ?? defaultFilters,
  );
  const [ideasOffset, setIdeasOffset] = useState(
    previousView?.ideasOffset ?? 0,
  );
  const [trashOffset, setTrashOffset] = useState(
    previousView?.trashOffset ?? 0,
  );
  useEffect(() => {
    cache.setQueryData<IdeaView>(ideasKey.view(id), {
      filters,
      ideasOffset,
      trashOffset,
    });
  }, [cache, filters, id, ideasOffset, trashOffset]);
  const [conversions, setConversions] = useState(() => new Map<string, Idea>());
  const [openConversion, setOpenConversion] = useState<string>();
  const [receipt, setReceipt] = useState<{
    message: string;
    trashed: boolean;
  }>();
  const path = ideaPath(id);
  return (
    <ProjectPage
      title={trashed ? t("ideas:recentlyDeleted") : t("ideas:captureTitle")}
      sidebar={
        <IdeaFiltersPanel
          filters={filters}
          trashed={trashed}
          change={(next) => {
            setFilters(next);
            setIdeasOffset(0);
          }}
        />
      }
      actions={
        !trashed && (
          <span className={styles.note}>{t("ideas:captureKeys")}</span>
        )
      }
    >
      <QuickCapture
        visible={!trashed}
        filtered={Boolean(
          filters.q || filters.tag || filters.status === "discarded",
        )}
      />
      {receipt?.trashed === trashed && (
        <p className={styles.receipt} role="status">
          {receipt.message}
        </p>
      )}
      <IdeaCollection
        key={trashed ? "trash" : "pool"}
        filters={filters}
        trashed={trashed}
        offset={trashed ? trashOffset : ideasOffset}
        setOffset={trashed ? setTrashOffset : setIdeasOffset}
        conversions={conversions}
        receipt={(message) => setReceipt({ message, trashed })}
        convert={(selected) => {
          if (!conversions.has(selected.id)) {
            setConversions(new Map(conversions).set(selected.id, selected));
          }
          setOpenConversion(selected.id);
        }}
      />
      {[...conversions.values()].map((selected) => (
        <ConvertIdea
          key={selected.id}
          idea={selected}
          open={openConversion === selected.id}
          saved={() => setReceipt({ message: t("ideas:converted"), trashed })}
          close={(keepRecord) => {
            setOpenConversion(undefined);
            if (!keepRecord) {
              setConversions((previous) => {
                const next = new Map(previous);
                next.delete(selected.id);
                return next;
              });
            }
          }}
        />
      ))}
      {idea && !trashed && (
        <IdeaEdit
          key={idea}
          ideaId={idea}
          close={() => void navigate(path)}
          saved={() => setReceipt({ message: t("ideas:edited"), trashed })}
        />
      )}
    </ProjectPage>
  );
}

registerNavigation({
  id: "ideas",
  area: "project",
  route: "/p/:project/ideas",
  labelKey: "ideas:title",
  order: 30,
});
registerShellRoute({ path: "/p/:project/ideas/:idea?", Component: IdeasPage });
registerProjectHeaderAction({
  id: "capture-idea",
  order: 30,
  Component: HeaderIdeaCapture,
});
