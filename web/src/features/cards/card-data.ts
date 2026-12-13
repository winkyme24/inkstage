import { ApiError } from "../../api/errors";
import type { Api } from "../../api/client";
import type { components } from "../../api/schema";
import type { Draft, DraftFields, DraftValue } from "../../shared/draft-store";

export type Card = components["schemas"]["EntityOutput"];
export type DeletedCard = components["schemas"]["DeletedEntityOutput"];
export type Snapshot = components["schemas"]["EntitySnapshot"];
export type Kind = components["schemas"]["EntityKind"];
type Content = components["schemas"]["EntityContent"];
type Changes = Partial<Omit<Content, "kind" | "sources">> & {
  sources?: Card["sources"];
  note?: string | null;
};
export const cardResource = "cards";
export const newCard = "new";
export const kinds = ["character", "place", "faction", "item", "lore"] as const;
export const pageSize = 24;
export const pathFor = (project_id: string, entity_id: string) => ({
  project_id,
  entity_id,
});

export function object(value: unknown): Record<string, DraftValue> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, DraftValue>)
    : {};
}

export function rows(value: unknown): Record<string, DraftValue>[] {
  return Array.isArray(value) ? value.map(object) : [];
}

export function string(value: unknown) {
  return typeof value === "string" ? value : "";
}

export function clean(value: string) {
  return value.replace(/[^\P{Cc}\n\r\t]/gu, "");
}

export function incompleteRows(fields: Partial<DraftFields>, base?: Card) {
  const unnamed = new Set(
    rows(base?.data.relations)
      .filter(({ label }) => !string(label).trim())
      .map(({ entity_id }) => entity_id),
  );
  const names = new Set<string>();
  return (
    rows(fields.sources).some(({ title }) => !string(title).trim()) ||
    rows(fields["data.relations"]).some(
      ({ entity_id, label }) =>
        !entity_id || (!string(label).trim() && !unnamed.has(entity_id)),
    ) ||
    rows(fields["data.extra_fields"]).some(({ key }) => {
      const name = string(key);
      if (!name.trim()) return true;
      if (names.has(name)) return true;
      names.add(name);
      return false;
    })
  );
}

export function at(value: unknown, path: string): DraftValue | undefined {
  if (!path) return undefined;
  return path
    .split(".")
    .reduce<unknown>((current, key) => object(current)[key], value) as
    DraftValue | undefined;
}

export function fieldValue(card: Snapshot, field: string): DraftValue {
  if (field === "aliases") return card.aliases.join("、");
  if (field === "data.extra_fields")
    return Object.entries(object(card.data.extra_fields)).map(
      ([key, value]) => ({
        key,
        value,
      }),
    );
  return at(card, field) ?? null;
}

export function displayValue(value: unknown): string {
  if (Array.isArray(value))
    return value.map(displayValue).filter(Boolean).join("\n");
  if (value && typeof value === "object")
    return Object.values(object(value))
      .map(displayValue)
      .filter(Boolean)
      .join(" · ");
  return typeof value === "string" ? value : "";
}

const editableFields = new Set([
  "name",
  "aliases",
  "summary",
  "secret",
  "provenance",
  "sources",
]);
const dataFields = new Set([
  "description",
  "atmosphere",
  "parent_place_id",
  "livelihood",
  "practice",
  "structure",
  "significance",
  "initial_holder_id",
  "content",
  "relations",
  "extra_fields",
  "persona.role",
  "persona.temperament",
  "persona.goals",
  "persona.appearance",
  "persona.voice",
  "persona.background",
  "true_self.identity",
  "true_self.motive",
  "true_self.hides",
]);

export function changedCardFields(card: Card, fields: Partial<DraftFields>) {
  return Object.fromEntries(
    Object.entries(fields).filter(
      ([field, value]) =>
        JSON.stringify(value) !== JSON.stringify(fieldValue(card, field)),
    ),
  );
}

export function cardFields(card: Card): DraftFields {
  return Object.fromEntries(
    [
      ...editableFields,
      ...Array.from(dataFields, (field) => `data.${field}`),
      "kind",
      "note",
      "data.parent_place",
      "data.initial_holder",
    ].map((field) => [field, fieldValue(card, field)]),
  );
}

export function mergeCard(
  card: Card,
  fields: Partial<DraftFields>,
  revision = card.revision,
): Card {
  const { note, ...changes } = writeFields(card, fields);
  void note;
  return { ...card, ...changes, revision };
}

function writeFields(base: Snapshot, fields: Partial<DraftFields>): Changes {
  const patch: Record<string, unknown> = {};
  const data = structuredClone(base.data);
  delete data.parent_place;
  delete data.initial_holder;
  if (Array.isArray(data.relations))
    data.relations = rows(data.relations).map(({ entity_id, label }) => ({
      entity_id,
      label,
    }));

  for (const [key, value] of Object.entries(fields)) {
    if (value === undefined) continue;
    if (key === "aliases") {
      patch.aliases = [
        ...new Set(
          string(value)
            .split(/[,，、]/u)
            .map((entry) => entry.trim())
            .filter(Boolean),
        ),
      ];
    } else if (key === "sources") {
      patch.sources = rows(value)
        .map(({ title, locator, url }) => ({
          title: string(title),
          locator: string(locator) || null,
          url: string(url) || null,
        }))
        .filter(({ title, locator, url }) => title || locator || url);
    } else if (editableFields.has(key) || key === "note") {
      patch[key] = value;
    } else if (key.startsWith("data.") && dataFields.has(key.slice(5))) {
      const [section = "", field] = key.slice(5).split(".");
      if (field) data[section] = { ...object(data[section]), [field]: value };
      else if (section === "extra_fields")
        data[section] = Object.fromEntries(
          rows(value)
            .filter(({ key }) => string(key).trim())
            .map(({ key, value }) => [string(key), string(value)]),
        );
      else if (section === "relations")
        data[section] = rows(value)
          .filter(({ entity_id }) => entity_id)
          .map(({ entity_id, label }) => ({ entity_id, label }));
      else data[section] = value;
      patch.data = data;
    }
  }
  return patch as Changes;
}

function confirmed(card: Card | undefined, id?: string): Card {
  if (
    !card ||
    (id !== undefined && card.id !== id) ||
    !Number.isInteger(card.revision)
  )
    throw new Error("The write response did not confirm the card revision.");
  return card;
}

export async function loadCard(
  api: Api,
  project: string,
  card: string,
  signal?: AbortSignal,
) {
  const result = await api.GET(
    "/api/projects/{project_id}/entities/{entity_id}",
    {
      params: { path: pathFor(project, card) },
      signal,
    },
  );
  return confirmed(result.data, card);
}

export function blankCard(project_id: string): Card {
  return {
    id: newCard,
    project_id,
    revision: 0,
    kind: "character",
    name: "",
    aliases: [],
    summary: null,
    sources: [],
    provenance: null,
    secret: false,
    data: {},
    created_at: "",
    updated_at: "",
  };
}

export async function saveCard(
  api: Api,
  draft: Draft,
  base: Card,
  revision = draft.revision,
) {
  const { projectId, resourceId } = draft.scope;
  if (resourceId === newCard) {
    const kind =
      kinds.find((kind) => kind === draft.fields.kind) ?? "character";
    const { note, ...content } = writeFields(base, draft.fields);
    void note;
    const body: Content = {
      ...content,
      kind,
      name: string(content.name),
      secret: content.secret ?? false,
    };
    return confirmed(
      (
        await api.POST("/api/projects/{project_id}/entities", {
          params: { path: { project_id: projectId } },
          body,
        })
      ).data,
    );
  }
  return confirmed(
    (
      await api.PATCH("/api/projects/{project_id}/entities/{entity_id}", {
        params: { path: pathFor(projectId, resourceId) },
        body: {
          ...writeFields(
            base,
            draft.revision === base.revision
              ? changedCardFields(base, draft.fields)
              : draft.fields,
          ),
          revision,
        },
      })
    ).data,
    resourceId,
  );
}

export function failureMessage(failure: unknown, fallback: string) {
  return failure instanceof ApiError ? failure.message : fallback;
}

export function isPlaceCycle(failure: unknown) {
  if (!(failure instanceof ApiError) || failure.code !== "validation_failed")
    return false;
  const { errors } = failure.params;
  return (
    Array.isArray(errors) &&
    errors.some((entry: unknown) => {
      const field = object(entry);
      return (
        field.field === "body.data.parent_place_id" &&
        field.type === "reference_cycle"
      );
    })
  );
}
