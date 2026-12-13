import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { CardPicker } from "../../shared/CardPicker";
import type {
  CardPickerKind,
  CardPickerSelection,
} from "../../shared/CardPicker";
import { Field } from "../../shared/Fields";
import { useApi } from "../../shell/api-context";
import { isSessionError } from "./api";
import { transferKeys } from "./keys";
import styles from "./TransferScreen.module.css";

const kinds = [
  "character",
  "place",
  "faction",
  "item",
  "lore",
] as const satisfies readonly CardPickerKind[];
const pageSize = 20;
// Each selected UUID is part of the native GET address. Bound its length.
const maxSelections = 100;

export function CardSelection({
  projectId,
  selected,
  onSelectionChange,
}: {
  projectId: string;
  selected: readonly CardPickerSelection[];
  onSelectionChange: (selected: CardPickerSelection[]) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [search, setSearch] = useState("");
  const [kind, setKind] = useState<CardPickerKind>();
  const [offset, setOffset] = useState(0);
  const query = search.trim();
  const cards = useQuery({
    queryKey: transferKeys.cards(projectId, kind, query, offset),
    retry: false,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET("/api/projects/{project_id}/entities", {
        params: {
          path: { project_id: projectId },
          query: { kind, q: query || undefined, offset, limit: pageSize + 1 },
        },
        signal,
      });
      if (!data) throw new Error("Missing card search results");
      return data.filter((card) => "aliases" in card);
    },
  });
  const failure =
    cards.isError && !isSessionError(cards.error)
      ? {
          message:
            cards.error instanceof ApiError
              ? cards.error.message
              : t("errors:unexpected"),
          retry: () => void cards.refetch(),
        }
      : undefined;
  const page = cards.data?.slice(0, pageSize) ?? [];
  const searchText = query.toLowerCase();
  const results = page.map(({ id, name, kind, aliases, summary }) => {
    const matchedAlias =
      searchText && !name.toLowerCase().includes(searchText)
        ? aliases.find((alias) => alias.toLowerCase().includes(searchText))
        : undefined;
    const summaryCharacters = Array.from(summary?.trim() ?? "");
    const excerpt =
      summaryCharacters.length > 80
        ? summaryCharacters.slice(0, 80).join("") + "…"
        : summaryCharacters.join("");
    const sharesName = page.some(
      (other) => other.id !== id && other.kind === kind && other.name === name,
    );
    const description = [
      matchedAlias && t("transfer:cardAlias", { alias: matchedAlias }),
      excerpt,
      sharesName && t("transfer:cardReference", { id: id.slice(-8) }),
    ]
      .filter(Boolean)
      .join(" · ");
    return { id, name, kind, description: description || undefined };
  });
  const hasNext = (cards.data?.length ?? 0) > pageSize;
  return (
    <div className={styles.picker}>
      <Field
        label={t("transfer:cardKind")}
        control={(props) => (
          <select
            {...props}
            value={kind ?? ""}
            onChange={(event) => {
              setKind(
                kinds.find((candidate) => candidate === event.target.value),
              );
              setOffset(0);
            }}
          >
            <option value="">{t("transfer:allCardKinds")}</option>
            {kinds.map((kind) => (
              <option key={kind} value={kind}>
                {t(`common:codes.EntityKind.${kind}`)}
              </option>
            ))}
          </select>
        )}
      />
      <CardPicker
        label={t("transfer:cardSearch")}
        query={search}
        onQueryChange={(value) => {
          setSearch(value);
          setOffset(0);
        }}
        results={results}
        selected={selected}
        onSelectionChange={onSelectionChange}
        maxSelections={maxSelections}
        state={
          cards.isPending
            ? "loading"
            : cards.isFetching
              ? "refreshing"
              : "ready"
        }
        error={failure}
        paging={
          offset > 0 || hasNext
            ? {
                page: offset / pageSize + 1,
                onPrevious:
                  offset > 0 ? () => setOffset(offset - pageSize) : undefined,
                onNext: hasNext
                  ? () => setOffset(offset + pageSize)
                  : undefined,
              }
            : undefined
        }
      />
    </div>
  );
}
