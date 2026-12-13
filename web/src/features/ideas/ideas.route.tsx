import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams, useSearchParams } from "react-router";
import type { components } from "../../api/schema";
import { Pagination, SelectionList } from "../../shared/Collection";
import { Field, SearchField } from "../../shared/Fields";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import { ProjectPage, SubNavigation } from "../../shared/ScreenLayout";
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
}: {
  filters: IdeaFilters;
  change: (filters: IdeaFilters) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id, writing_language: language } = useProject();
  const tags = useQuery({
    queryKey: ideasKey.tags(id),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/ideas/tags", {
          params: { path: { project_id: id } },
          signal,
        })
      ).data,
  });
  const failure = visibleFailure(tags.error);
  const number = new Intl.NumberFormat(i18n.resolvedLanguage ?? i18n.language);
  return (
    <div className={styles.filters}>
      <SearchField
        label={t("ideas:search")}
        value={filters.q}
        onChange={(q) => change({ ...filters, q })}
      />
      <Field
        label={t("ideas:status")}
        control={(props) => (
          <select
            {...props}
            value={filters.status}
            onChange={(event) => {
              const status = statuses.find(
                (value) => value === event.target.value,
              );
              if (status) change({ ...filters, status });
            }}
          >
            {statuses.map((status) => (
              <option key={status} value={status}>
                {t(`common:codes.StatusFilter.${status}`)}
              </option>
            ))}
          </select>
        )}
      />
      <h2>{t("ideas:tags")}</h2>
      {filters.tag && (
        <button type="button" onClick={() => change({ ...filters, tag: "" })}>
          {t("ideas:clearTag")}
        </button>
      )}
      {failure ? (
        <ErrorState
          heading="h3"
          message={failure.message}
          retry={() => void tags.refetch()}
        />
      ) : (
        <SelectionList
          label={t("ideas:tags")}
          state={
            tags.isPending
              ? "loading"
              : tags.isFetching
                ? "refreshing"
                : "ready"
          }
          selectedId={filters.tag || undefined}
          onSelect={(tag) =>
            change({ ...filters, tag: filters.tag === tag ? "" : tag })
          }
          rows={(tags.data ?? []).map(({ tag, count }) => ({
            id: tag,
            title: tag,
            meta: <span lang={language}>{number.format(count)}</span>,
          }))}
          empty={<p className={styles.note}>{t("ideas:noTags")}</p>}
        />
      )}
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
}: {
  filters: IdeaFilters;
  trashed: boolean;
  offset: number;
  setOffset: (offset: number) => void;
  convert: (idea: Idea) => void;
  conversions: ReadonlyMap<string, Idea>;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const { id } = useProject();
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
  });
  const failure = visibleFailure(query.error);
  if (failure)
    return (
      <ErrorState
        heading="h2"
        message={failure.message}
        retry={() => void query.refetch()}
      />
    );
  if (!query.data) return <LoadingState />;
  const entries = query.data.slice(0, pageSize);
  const deleted = entries.filter(
    (idea): idea is components["schemas"]["DeletedIdeaOutput"] =>
      "deleted_at" in idea,
  );
  return (
    <section
      aria-label={trashed ? t("ideas:recentlyDeleted") : t("ideas:results")}
      aria-busy={query.isFetching || undefined}
    >
      {entries.length ? (
        <ul className={styles.ideas} role="list">
          {trashed
            ? deleted.map((idea) => (
                <DeletedIdeaRow key={idea.id} idea={idea} />
              ))
            : entries.map((idea) => (
                <IdeaRow
                  key={idea.id}
                  idea={idea}
                  convert={() => convert(idea)}
                  resuming={conversions.has(idea.id)}
                />
              ))}
        </ul>
      ) : (
        <EmptyState
          heading="h2"
          title={trashed ? t("ideas:trashEmpty") : t("ideas:listEmpty")}
          description={
            trashed ? t("ideas:trashEmptyHelp") : t("ideas:listEmptyHelp")
          }
        />
      )}
      {(offset > 0 || query.data.length > pageSize) && (
        <Pagination
          page={offset / pageSize + 1}
          onPrevious={
            offset > 0 ? () => setOffset(offset - pageSize) : undefined
          }
          onNext={
            query.data.length > pageSize
              ? () => setOffset(offset + pageSize)
              : undefined
          }
        />
      )}
    </section>
  );
}

function IdeasPage() {
  const { t } = useTranslation();
  const { id } = useProject();
  const [search] = useSearchParams();
  const { idea } = useParams();
  const navigate = useNavigate();
  const trashed = search.get("view") === "trash";
  const [filters, setFilters] = useState(defaultFilters);
  const [ideasOffset, setIdeasOffset] = useState(0);
  const [trashOffset, setTrashOffset] = useState(0);
  const [conversions, setConversions] = useState(() => new Map<string, Idea>());
  const [openConversion, setOpenConversion] = useState<string>();
  const path = ideaPath(id);
  return (
    <ProjectPage
      title={t("ideas:title")}
      sidebar={
        trashed ? undefined : (
          <IdeaFiltersPanel
            filters={filters}
            change={(next) => {
              setFilters(next);
              setIdeasOffset(0);
            }}
          />
        )
      }
      subNavigation={
        <SubNavigation
          label={t("ideas:view")}
          items={[
            { href: path, label: t("ideas:pool"), current: !trashed },
            {
              href: `${path}?view=trash`,
              label: t("ideas:recentlyDeleted"),
              current: trashed,
            },
          ]}
        />
      }
    >
      {!trashed && <QuickCapture />}
      <IdeaCollection
        filters={filters}
        trashed={trashed}
        offset={trashed ? trashOffset : ideasOffset}
        setOffset={trashed ? setTrashOffset : setIdeasOffset}
        conversions={conversions}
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
        <IdeaEdit ideaId={idea} close={() => void navigate(path)} />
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
