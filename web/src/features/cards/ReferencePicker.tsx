import { keepNewestRevision } from "../../shared/record-cache";
import { QuietAction } from "../../shared/Actions";
import { useQueries, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { CardPicker } from "../../shared/CardPicker";
import { Dialog } from "../../shared/Dialog";
import { useApi } from "../../shell/api-context";
import { failureMessage, loadCard } from "./card-data";
import type { Kind } from "./card-data";
import { cardKeys } from "./keys";
import styles from "./Cards.module.css";

const limit = 12;

function useReferenceName(project: string, id: string, missing?: boolean) {
  const { t } = useTranslation();
  const api = useApi();
  const target = useQuery({
    queryKey: cardKeys.detail(project, id),
    structuralSharing: keepNewestRevision,
    queryFn: ({ signal }) => loadCard(api, project, id, signal),
    enabled: Boolean(id) && !missing,
  });
  return missing || target.isError
    ? t("cards:missing")
    : (target.data?.name ?? t("common:loading"));
}

export function ReferenceName({
  project,
  id,
  missing,
}: {
  project: string;
  id: string;
  missing?: boolean;
}) {
  return <span>{useReferenceName(project, id, missing)}</span>;
}

export function ReferencePicker({
  project,
  label,
  id,
  missing,
  kinds,
  onChange,
  error,
  exclude,
  showLabel,
}: {
  project: string;
  label: string;
  id: string;
  missing?: boolean;
  kinds: readonly Kind[];
  onChange: (id: string | null) => void;
  error?: string;
  exclude?: string;
  showLabel?: boolean;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const name = useReferenceName(project, id, missing);
  const matches = useQueries({
    queries: kinds.map((kind) => ({
      queryKey: cardKeys.picker(project, [kind], query, page),
      queryFn: async ({ signal }: { signal: AbortSignal }) =>
        (
          await api.GET("/api/projects/{project_id}/entities", {
            params: {
              path: { project_id: project },
              query: {
                kind,
                q: query.trim() || undefined,
                limit: limit + 1,
                offset: page * limit,
              },
            },
            signal,
          })
        ).data ?? [],
      enabled: open,
    })),
  });
  const loadError = matches.find((match) => match.isError)?.error;
  return (
    <>
      <div className={styles.inline}>
        {showLabel && id && <span>{label}</span>}
        <QuietAction
          type="button"
          onClick={() => setOpen(true)}
          aria-label={label}
        >
          {id ? name : label}
        </QuietAction>
        {id && (
          <QuietAction type="button" onClick={() => onChange(null)}>
            {t("cards:clearReference")}
          </QuietAction>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      <Dialog open={open} title={label} onOpenChange={setOpen}>
        <CardPicker
          label={label}
          query={query}
          onQueryChange={(value) => {
            setQuery(value);
            setPage(0);
          }}
          results={matches.flatMap((match) =>
            (match.data ?? [])
              .slice(0, limit)
              .filter((card) => card.id !== exclude),
          )}
          selected={[]}
          maxSelections={1}
          onSelectionChange={([card]) => {
            if (card) {
              onChange(card.id);
              setOpen(false);
            }
          }}
          state={matches.some((match) => match.isPending) ? "loading" : "ready"}
          error={
            loadError
              ? {
                  message: failureMessage(loadError, t("cards:requestFailed")),
                  retry: () => {
                    for (const match of matches) void match.refetch();
                  },
                }
              : undefined
          }
          paging={{
            page: page + 1,
            onPrevious: page ? () => setPage(page - 1) : undefined,
            onNext: matches.some((match) => (match.data?.length ?? 0) > limit)
              ? () => setPage(page + 1)
              : undefined,
          }}
        />
      </Dialog>
    </>
  );
}
