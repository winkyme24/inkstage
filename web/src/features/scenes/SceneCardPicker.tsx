import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { PrimaryAction, QuietAction } from "../../shared/Actions";
import { CardPicker } from "../../shared/CardPicker";
import type {
  CardPickerSelection,
  CardPickerKind,
} from "../../shared/CardPicker";
import { Dialog } from "../../shared/Dialog";
import { useApi } from "../../shell/api-context";
import { sceneKeys } from "./keys";

const pageSize = 20;

export function SceneCardPicker({
  project,
  kind,
  title,
  initial,
  max,
  close,
  change,
}: {
  project: string;
  kind?: CardPickerKind;
  title: string;
  initial: CardPickerSelection[];
  max: number;
  close: () => void;
  change: (cards: CardPickerSelection[]) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [term, setTerm] = useState("");
  const [page, setPage] = useState(1);
  const [selection, setSelection] = useState(initial);
  const cards = useQuery({
    queryKey: sceneKeys.cards(project, kind ?? "", term, page),
    placeholderData: keepPreviousData,
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/projects/{project_id}/entities", {
          params: {
            path: { project_id: project },
            query: {
              kind,
              q: term || undefined,
              offset: (page - 1) * pageSize,
              limit: pageSize + 1,
            },
          },
          signal,
        })
      ).data!,
  });
  const hasNext = (cards.data?.length ?? 0) > pageSize;
  return (
    <Dialog
      open
      wide
      title={title}
      onOpenChange={(open) => {
        if (!open) close();
      }}
      actions={
        <>
          <QuietAction onClick={close}>{t("patterns:cancel")}</QuietAction>
          <PrimaryAction
            onClick={() => {
              change(selection);
              close();
            }}
          >
            {t("scenes:useCards")}
          </PrimaryAction>
        </>
      }
    >
      <CardPicker
        label={title}
        query={term}
        onQueryChange={(value) => {
          setTerm(value);
          setPage(1);
        }}
        results={
          cards.isPlaceholderData ? [] : (cards.data ?? []).slice(0, pageSize)
        }
        selected={selection}
        onSelectionChange={setSelection}
        maxSelections={max}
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
