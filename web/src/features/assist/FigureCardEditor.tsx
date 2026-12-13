import { useQueries, useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import type { components } from "../../api/schema";
import { Field, GrowingTextarea } from "../../shared/Fields";
import { Notice } from "../../shared/Notice";
import { useApi } from "../../shell/api-context";
import { assistCardKeys } from "./keys";
import styles from "./Adoption.module.css";

type Schema = components["schemas"];
export type FigureCardDraft = Schema["EntityContent"];
export type FigureTie = Schema["FigureContent"]["ties"][number];
type Fields = Record<string, unknown>;

function values(value: unknown): Fields {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Fields)
    : {};
}

const comparable = (name: string) =>
  name.normalize("NFKC").trim().toLowerCase();

export function useFigureMatches(
  projectId: string,
  card: FigureCardDraft | undefined,
  refusedIds: string[],
) {
  const api = useApi();
  const names = [card?.name ?? "", ...(card?.aliases ?? [])].filter((name) =>
    name.trim(),
  );
  return useQuery({
    queryKey: assistCardKeys.matches(projectId, card?.kind, names, refusedIds),
    enabled: Boolean(card && names.length),
    staleTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const found = new Map<string, Schema["EntityOutput"]>();
      const wanted = new Set(names.map(comparable));
      for (const q of names) {
        let offset = 0;
        for (;;) {
          const { data } = await api.GET(
            "/api/projects/{project_id}/entities",
            {
              params: {
                path: { project_id: projectId },
                query: { kind: card?.kind, q, offset, limit: 100 },
              },
              signal,
            },
          );
          for (const candidate of data ?? [])
            if (
              "aliases" in candidate &&
              [candidate.name, ...candidate.aliases].some((name) =>
                wanted.has(comparable(name)),
              )
            )
              found.set(candidate.id, candidate);
          if (!data || data.length < 100) break;
          offset += data.length;
        }
      }
      for (const id of refusedIds) {
        if (found.has(id)) continue;
        const { data } = await api.GET(
          "/api/projects/{project_id}/entities/{entity_id}",
          {
            params: { path: { project_id: projectId, entity_id: id } },
            signal,
          },
        );
        if (data) found.set(data.id, data);
      }
      return [...found.values()];
    },
  });
}

export function FigureCardEditor({
  card,
  projectId,
  existing,
  matches = [],
  change,
  choose,
  language,
  ties = [],
  readOnly = false,
}: {
  card: FigureCardDraft;
  projectId: string;
  existing?: string;
  matches?: Schema["EntityOutput"][];
  change?: (card: FigureCardDraft) => void;
  choose?: (id: string | undefined) => void;
  language: string;
  ties?: FigureTie[];
  readOnly?: boolean;
}) {
  const { t } = useTranslation();
  const selected = matches.find(({ id }) => existing === id);
  const shown = selected ?? card;
  const readonly = Boolean(selected) || readOnly;
  const data = shown.data ?? {};
  const fields: [string, string, string?][] =
    card.kind === "character"
      ? [
          ["role", t("assist:who"), "persona"],
          ["temperament", t("assist:cardTemperament"), "persona"],
          ["goals", t("assist:wants"), "persona"],
          ["appearance", t("assist:cardAppearance"), "persona"],
          ["voice", t("assist:cardVoice"), "persona"],
          ["background", t("assist:cardBackground"), "persona"],
          ["identity", t("assist:cardHiddenIdentity"), "true_self"],
          ["motive", t("assist:cardHiddenMotive"), "true_self"],
          ["hides", t("assist:cardHiddenHides"), "true_self"],
        ]
      : [
          ["description", t("assist:cardDescription")],
          ["practice", t("assist:methods")],
          ["livelihood", t("assist:cardLivelihood")],
          ["structure", t("assist:cardStructure")],
        ];
  const readRow = (label: string, value: string) =>
    value.trim() ? (
      <div key={label} className={styles.figureReadRow}>
        <dt>{label}</dt>
        <dd lang={language}>{value}</dd>
      </div>
    ) : null;
  const field = (key: string, label: string, group?: string) => {
    const part = group ? values(data[group]) : data;
    const value = typeof part[key] === "string" ? part[key] : "";
    if (readonly) return readRow(label, value);
    return (
      <Field
        key={key}
        className={styles.figureField}
        label={label}
        control={(props) => (
          <GrowingTextarea
            {...props}
            lang={language}
            rows={1}
            value={value}
            onChange={(text) =>
              change?.({
                ...card,
                data: group
                  ? { ...data, [group]: { ...part, [key]: text || null } }
                  : { ...data, [key]: text || null },
              })
            }
          />
        )}
      />
    );
  };
  const publicFields = fields.filter(([, , group]) => group !== "true_self");
  const hidden = fields.filter(([, , group]) => group === "true_self");
  const hiddenRows = hidden
    .map(([key, label, group]) => field(key, label, group))
    .filter(Boolean);
  const aliases = shown.aliases?.join("、") ?? "";
  return (
    <section className={styles.figureFields}>
      <h3 className={styles.heading}>
        {readOnly
          ? t("assist:figureLocalDraft")
          : selected
            ? t("assist:figureReuseTitle", { name: selected.name })
            : card.kind === "character"
              ? t("assist:figureCreateCharacter")
              : t("assist:figureCreateFaction")}
      </h3>
      {matches.length > 0 && (
        <>
          <Notice>
            {selected
              ? t("assist:figureReuseHelp")
              : t("assist:figureMatchHelp")}
          </Notice>
          <Field
            className={styles.figureField}
            label={t("assist:figureMatch")}
            control={(props) => (
              <select
                {...props}
                value={existing ?? ""}
                onChange={(event) => choose?.(event.target.value || undefined)}
              >
                <option value="">{t("assist:figureChooseMatch")}</option>
                {matches.map((candidate) => (
                  <option key={candidate.id} value={candidate.id}>
                    {candidate.name}
                    {candidate.aliases.length > 0
                      ? " · " + candidate.aliases.join("、")
                      : ""}
                  </option>
                ))}
              </select>
            )}
          />
        </>
      )}
      {readonly ? (
        <dl className={styles.figureReadFields}>
          {readRow(t("assist:cardName"), shown.name)}
          {readRow(t("assist:cardSummary"), shown.summary ?? "")}
          {readRow(t("assist:cardAliases"), aliases)}
          {publicFields.map(([key, label, group]) => field(key, label, group))}
        </dl>
      ) : (
        <div className={styles.figureEditable}>
          <Field
            className={styles.figureField}
            label={t("assist:cardName")}
            control={(props) => (
              <input
                {...props}
                lang={language}
                value={shown.name}
                onChange={(event) =>
                  change?.({ ...card, name: event.target.value })
                }
              />
            )}
          />
          <Field
            className={styles.figureField}
            label={t("assist:cardSummary")}
            control={(props) => (
              <GrowingTextarea
                {...props}
                lang={language}
                rows={1}
                value={shown.summary ?? ""}
                onChange={(summary) => change?.({ ...card, summary })}
              />
            )}
          />
          <dl className={styles.figureReadFields}>
            {readRow(
              t("assist:cardAliases"),
              aliases || t("assist:cardNoValue"),
            )}
          </dl>
          {publicFields.map(([key, label, group]) => field(key, label, group))}
        </div>
      )}
      {hiddenRows.length > 0 && (
        <section className={styles.figureHidden}>
          <h4>{t("assist:cardHidden")}</h4>
          {readonly ? (
            <dl className={styles.figureReadFields}>{hiddenRows}</dl>
          ) : (
            <div className={styles.figureEditable}>{hiddenRows}</div>
          )}
        </section>
      )}
      {selected ? (
        <ExistingTies
          projectId={projectId}
          relations={data.relations}
          language={language}
        />
      ) : (
        <FigureTies ties={ties} language={language} />
      )}
    </section>
  );
}

function ExistingTies({
  projectId,
  relations,
  language,
}: {
  projectId: string;
  relations: unknown;
  language: string;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const rows = (Array.isArray(relations) ? relations : [])
    .map(values)
    .flatMap(({ entity_id, label }) =>
      typeof entity_id === "string" && typeof label === "string"
        ? [{ id: entity_id, label }]
        : [],
    );
  const ids = [...new Set(rows.map(({ id }) => id))];
  const targets = useQueries({
    queries: ids.map((id) => ({
      queryKey: assistCardKeys.detail(projectId, id),
      queryFn: async ({ signal }: { signal: AbortSignal }) =>
        (
          await api.GET("/api/projects/{project_id}/entities/{entity_id}", {
            params: { path: { project_id: projectId, entity_id: id } },
            signal,
          })
        ).data ?? null,
    })),
  });
  if (!rows.length) return null;
  const byId = new Map(ids.map((id, index) => [id, targets[index]]));
  return (
    <>
      <h4>{t("assist:ties")}</h4>
      <dl className={styles.figureReadFields}>
        {rows.map(({ id, label }, index) => (
          <div key={index} className={styles.figureReadRow}>
            <dt lang={language}>
              {byId.get(id)?.data?.name ??
                (byId.get(id)?.isPending
                  ? t("common:loading")
                  : t("assist:unknownEffect"))}
            </dt>
            <dd lang={language}>{label}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

export function FigureTies({
  ties,
  language,
}: {
  ties: FigureTie[];
  language: string;
}) {
  const { t } = useTranslation();
  if (!ties.length) return null;
  return (
    <>
      <h4>{t("assist:ties")}</h4>
      <dl className={styles.figureReadFields}>
        {ties.map(({ name, how, written }, index) => (
          <div className={styles.figureReadRow} key={index}>
            <dt lang={language}>{name}</dt>
            <dd>
              <span lang={language}>{how}</span>
              {!written && <p>{t("assist:figureTieNotWritten")}</p>}
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}
