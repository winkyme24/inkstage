import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { CardPicker } from "../../shared/CardPicker";
import type { CardPickerSelection } from "../../shared/CardPicker";
import { Dialog } from "../../shared/Dialog";
import { useApi } from "../../shell/api-context";
import { outlineKeys } from "./keys";

const pageSize = 20;

export function OutlinePicker({
  project,
  selected,
  close,
  change,
}: {
  project: string;
  selected: CardPickerSelection[];
  close: () => void;
  change: (cards: CardPickerSelection[]) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [selection, setSelection] = useState(selected);
  const cards = useQuery({
    queryKey: outlineKeys.cards(project, query, page),
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/entities", {
          params: {
            path: { project_id: project },
            query: {
              q: query || undefined,
              offset: (page - 1) * pageSize,
              limit: pageSize + 1,
            },
          },
          signal,
        })
      ).data ?? [],
    placeholderData: keepPreviousData,
  });
  const hasNext = (cards.data?.length ?? 0) > pageSize;
  const results = cards.isPlaceholderData
    ? []
    : (cards.data ?? []).slice(0, pageSize);
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
      title={t("outline:editCards")}
      wide
      actions={
        <>
          <QuietAction onClick={close}>{t("patterns:cancel")}</QuietAction>
          <PrimaryAction
            onClick={() => {
              change(selection);
              close();
            }}
          >
            {t("patterns:save")}
          </PrimaryAction>
        </>
      }
    >
      <CardPicker
        label={t("outline:involved")}
        query={query}
        onQueryChange={(value) => {
          setQuery(value);
          setPage(1);
        }}
        results={results}
        selected={selection}
        onSelectionChange={setSelection}
        maxSelections={30}
        state={
          cards.isPending
            ? "loading"
            : cards.isFetching
              ? "refreshing"
              : "ready"
        }
        error={
          cards.error
            ? {
                message: cards.error.message,
                retry: () => void cards.refetch(),
              }
            : undefined
        }
        paging={
          page > 1 || hasNext
            ? {
                page,
                onPrevious: page > 1 ? () => setPage(page - 1) : undefined,
                onNext:
                  hasNext && !cards.isPlaceholderData
                    ? () => setPage(page + 1)
                    : undefined,
              }
            : undefined
        }
      />
    </Dialog>
  );
}
