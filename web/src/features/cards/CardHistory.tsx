import { QuietAction, PrimaryAction } from "../../shared/Actions";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useApi } from "../../shell/api-context";
import { Pagination } from "../../shared/Collection";
import { CollapsibleSection } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../../shared/RegionStates";
import {
  displayValue,
  failureMessage,
  fieldValue,
  object,
  pageSize,
  pathFor,
  rows,
  string,
} from "./card-data";
import type { Card, Snapshot } from "./card-data";
import { useCardLabels } from "./CardFields";
import { cardKeys } from "./keys";
import { ReferenceName } from "./ReferencePicker";
import styles from "./Cards.module.css";

type Props = { project: string; card: Card; revision?: number };

export function CardHistory(
  props: Props &
    (
      | { sidebar: true; select: (revision: number) => void }
      | {
          sidebar?: false;
          language: string;
          back: () => void;
          restore: (revision: number) => void;
        }
    ),
) {
  return props.sidebar ? <Versions {...props} /> : <VersionDetail {...props} />;
}

function Versions({
  project,
  card,
  revision,
  select,
}: Props & { select: (revision: number) => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [page, setPage] = useState(0);
  const result = useQuery({
    queryKey: cardKeys.history(project, card.id, page),
    queryFn: async ({ signal }) =>
      (
        await api.GET(
          "/api/projects/{project_id}/entities/{entity_id}/revisions",
          {
            params: {
              path: pathFor(project, card.id),
              query: { limit: pageSize + 1, offset: page * pageSize },
            },
            signal,
          },
        )
      ).data ?? [],
  });
  const date = new Intl.DateTimeFormat(i18n.language, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
  return (
    <div className={styles.listArea}>
      <h2>{t("cards:history")}</h2>
      {result.isPending ? (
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
            {result.data.slice(0, pageSize).map((entry) => (
              <li key={entry.revision}>
                <button
                  type="button"
                  className={styles.row}
                  aria-current={
                    entry.revision === (revision ?? card.revision)
                      ? "true"
                      : undefined
                  }
                  onClick={() => select(entry.revision)}
                >
                  {entry.revision === (revision ?? card.revision) && (
                    <span aria-hidden="true">›</span>
                  )}
                  <span>
                    {t("cards:revision", { revision: entry.revision })}
                  </span>
                  <span className={styles.rowMeta}>
                    {entry.revision === card.revision
                      ? t("cards:currentVersion")
                      : date.format(new Date(entry.created_at))}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {(page > 0 || result.data.length > pageSize) && (
            <Pagination
              page={page + 1}
              onPrevious={page ? () => setPage(page - 1) : undefined}
              onNext={
                result.data.length > pageSize
                  ? () => setPage(page + 1)
                  : undefined
              }
            />
          )}
        </>
      )}
    </div>
  );
}

function VersionDetail({
  project,
  card,
  revision: chosen,
  language,
  back,
  restore,
}: Props & {
  language: string;
  back: () => void;
  restore: (revision: number) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const revision = chosen ?? card.revision;
  const result = useQuery({
    queryKey: cardKeys.revision(project, card.id, revision),
    queryFn: ({ signal }) =>
      api
        .GET(
          "/api/projects/{project_id}/entities/{entity_id}/revisions/{revision}",
          {
            params: { path: { ...pathFor(project, card.id), revision } },
            signal,
          },
        )
        .then(({ data }) => data),
  });
  const date = new Intl.DateTimeFormat(i18n.language, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
  return (
    <article className={styles.history}>
      <header className={styles.heading}>
        <h1>
          {t("cards:versionTitle", {
            name: result.data?.snapshot.name ?? card.name,
            revision,
          })}
        </h1>
        <div className={styles.meta}>
          <QuietAction type="button" onClick={back}>
            {t("cards:backToCard")}
          </QuietAction>
          {result.data && revision !== card.revision && (
            <PrimaryAction type="button" onClick={() => restore(revision)}>
              {t("cards:restoreVersion")}
            </PrimaryAction>
          )}
        </div>
      </header>
      {result.isPending ? (
        <LoadingState />
      ) : result.isError ? (
        <ErrorState
          heading="h2"
          message={failureMessage(result.error, t("cards:requestFailed"))}
          retry={() => void result.refetch()}
        />
      ) : result.data ? (
        <>
          <Notice>
            <time dateTime={result.data.created_at}>
              {date.format(new Date(result.data.created_at))}
            </time>
            {"　"}
            {result.data.note}
          </Notice>
          <SnapshotView
            project={project}
            snapshot={result.data.snapshot}
            language={language}
          />
        </>
      ) : (
        <EmptyState
          heading="h2"
          title={t("cards:noVersion")}
          description={t("cards:selectVersion")}
        />
      )}
    </article>
  );
}

function SnapshotView({
  project,
  snapshot,
  language,
}: {
  project: string;
  snapshot: Snapshot;
  language: string;
}) {
  const { t } = useTranslation();
  const { fields, persona, hidden, byKind } = useCardLabels();
  const character = snapshot.kind === "character";
  const lore = snapshot.kind === "lore";
  const publicFields = [
    { path: "name", label: character ? fields.name : t("cards:otherName") },
    { path: "summary", label: fields.summary },
    ...(snapshot.kind === "character" ? persona : byKind[snapshot.kind]),
  ];
  if (snapshot.kind === "place")
    publicFields.push({
      path: "data.parent_place_id",
      label: fields["data.parent_place_id"],
    });
  if (snapshot.kind === "item")
    publicFields.push({
      path: "data.initial_holder_id",
      label: fields["data.initial_holder_id"],
    });
  const additionalFields = [
    ...(character
      ? [{ path: "data.relations", label: fields["data.relations"] }]
      : []),
    ...(lore
      ? [
          { path: "provenance", label: fields.provenance },
          { path: "sources", label: fields.sources },
        ]
      : []),
    { path: "data.extra_fields", label: fields["data.extra_fields"] },
  ];
  function readValue(path: string) {
    const value = fieldValue(snapshot, path);
    if (path === "name")
      return [snapshot.name, ...snapshot.aliases].join(" · ");
    if (path === "data.relations") {
      const relations = rows(value);
      return relations.length
        ? relations.map((relation, index) => (
            <div key={index}>
              {string(relation.label) && `${string(relation.label)} · `}
              <ReferenceName
                project={project}
                id={string(relation.entity_id)}
                missing={relation.missing === true}
              />
            </div>
          ))
        : null;
    }
    if (path === "data.parent_place_id" || path === "data.initial_holder_id") {
      const id = string(value);
      return id ? (
        <ReferenceName
          project={project}
          id={id}
          missing={
            object(fieldValue(snapshot, path.slice(0, -3))).missing === true
          }
        />
      ) : null;
    }
    return displayValue(value);
  }
  function details(fields: { path: string; label: string }[]) {
    return (
      <dl className={styles.readFields}>
        {fields.map(({ path, label }) => {
          const value = readValue(path);
          return value ? (
            <div key={path}>
              <dt>{label}</dt>
              <dd lang={language}>{value}</dd>
            </div>
          ) : null;
        })}
      </dl>
    );
  }
  return (
    <>
      <section>
        <h2>{character ? t("cards:publicSide") : t("cards:details")}</h2>
        {details(publicFields)}
      </section>
      {character && (
        <section>
          <h2>{t("cards:hiddenSide")}</h2>
          {details(hidden)}
        </section>
      )}
      <CollapsibleSection
        title={
          character
            ? t("cards:historyRelations")
            : lore
              ? t("cards:historySources")
              : fields["data.extra_fields"]
        }
      >
        {details(additionalFields)}
      </CollapsibleSection>
    </>
  );
}
