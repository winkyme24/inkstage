import type { Api } from "../../api/client";
import type { components } from "../../api/schema";
import { ApiError } from "../../api/errors";
import type { DraftValue } from "../../shared/draft-store";

type Schema = components["schemas"];
type Settings = Schema["ProjectSettings"];
type Identity = Pick<Schema["ProjectOutput"], "name" | "writing_language">;
export type Genre = Schema["Genre"];
export type TargetForm = Schema["TargetForm"];
export type Rigour = Schema["Rigour"];
export type ReviewCheck = Schema["ReviewCheck"];
export type Rule = Schema["ProjectRuleOutput"];
export type RuleFields = { text: string; applies_to: ReviewCheck | null };
export type ProjectFields = {
  name: string;
  writing_language: string;
  theme: string;
  genres: Genre[];
  genre_other: string;
  tags: string;
  target_forms: TargetForm[];
  logic: Rigour;
  setting: Rigour;
};

export const settingsResource = "project-settings";
export const ruleResource = "rules";
export const newRuleId = "new";
export const pageSize = 12;

export const genres = [
  "wuxia",
  "xianxia",
  "xuanhuan",
  "fantasy",
  "scifi",
  "apocalypse",
  "infinite_flow",
  "system",
  "suspense",
  "mystery",
  "thriller",
  "horror",
  "supernatural",
  "crime",
  "history",
  "alt_history",
  "intrigue",
  "palace",
  "military",
  "espionage",
  "urban",
  "workplace",
  "business",
  "family",
  "youth",
  "literary",
  "biography",
  "romance",
  "sweet_romance",
  "angst",
  "lgbtq",
  "comedy",
  "time_travel",
  "rebirth",
  "esports",
  "sports",
  "light_novel",
  "children",
  "other",
] as const satisfies readonly Genre[];
export const targetForms = [
  "novel",
  "film",
  "audio_drama",
  "web_serial",
  "short_drama",
  "series",
  "animation",
  "comic",
] as const satisfies readonly TargetForm[];
export const rigours = [
  "high",
  "medium",
  "low",
] as const satisfies readonly Rigour[];
export const checks = [
  "logic",
  "setting",
  "knowledge",
  "motive",
  "providence",
] as const satisfies readonly ReviewCheck[];

export type Edits<T> = { [K in keyof T]: { before: T[K]; value: T[K] } };

export function fieldEdit<T, Key extends keyof T>(
  base: T,
  edits: Partial<Edits<T>> | undefined,
  key: Key,
  value: T[Key],
): Edits<T>[Key] {
  const previous = edits?.[key];
  return {
    before: previous ? previous.before : base[key],
    value,
  } as Edits<T>[Key];
}

export function track<T extends Record<string, DraftValue>>(
  record: T,
): Edits<T> {
  return Object.fromEntries(
    Object.entries(record).map(([key, value]) => [
      key,
      { before: value, value },
    ]),
  ) as Edits<T>;
}

export function applyEdits<T extends Record<string, DraftValue>>(
  record: T,
  edits: Partial<Edits<T>>,
): T {
  return {
    ...record,
    ...Object.fromEntries(
      Object.entries(edits).map(([key, edit]) => [key, edit.value]),
    ),
  };
}

export function conflictingFields<T extends Record<string, DraftValue>>(
  latest: T,
  edits: Partial<Edits<T>>,
  compared?: T,
  ownSave?: Partial<T>,
) {
  return (Object.keys(edits) as (keyof T)[]).filter((key) => {
    const edit = edits[key];
    return (
      edit &&
      !equal(latest[key], edit.value) &&
      !equal(latest[key], compared ? compared[key] : edit.before) &&
      !equal(latest[key], ownSave?.[key])
    );
  });
}

async function withProjectWrite<T>(id: string, write: () => Promise<T>) {
  // Settings are a whole-document PUT. Serialize this screen's browser tabs
  // so each writer reads the document after the previous writer commits.
  return navigator.locks
    ? navigator.locks.request(`inkstage:project-settings:${id}`, write)
    : write();
}

function revisionConflict() {
  return new ApiError(409, "revision_conflict", "Record changed");
}

export function settingsPath(id: string, ruleId?: string) {
  const base = `/p/${id}/settings`;
  return ruleId ? `${base}/${ruleId}` : base;
}

export function equal(
  left: DraftValue | undefined,
  right: DraftValue | undefined,
) {
  return JSON.stringify(left) === JSON.stringify(right);
}

export function hasText(value: string, limit: number) {
  return Boolean(value.trim()) && Array.from(value).length <= limit;
}

export const withoutRevision = () => 0;

export function acceptedFields<T extends Record<string, DraftValue>>(
  fields: Partial<Edits<T>>,
  confirmed: T,
): Partial<T> {
  return Object.fromEntries(
    Object.keys(fields).map((key) => [key, confirmed[key]]),
  ) as Partial<T>;
}

export function tagsOf(text: string) {
  return text
    .split(/[,，、]/u)
    .map((tag) => tag.trim())
    .filter(Boolean);
}

export function projectFields(
  project: Identity,
  settings: Settings,
): ProjectFields {
  return {
    name: project.name,
    writing_language: project.writing_language,
    theme: settings.theme ?? "",
    genres: settings.genres ?? [],
    genre_other: settings.genre_other ?? "",
    tags: (settings.tags ?? []).join(", "),
    target_forms: settings.target_forms ?? [],
    logic: settings.rigour?.logic ?? "medium",
    setting: settings.rigour?.setting ?? "medium",
  };
}

function identity(form: ProjectFields): Identity {
  return { name: form.name, writing_language: form.writing_language };
}

export function settingsDocument(form: ProjectFields): Settings {
  return {
    schema_version: 2,
    theme: form.theme || null,
    genres: form.genres,
    genre_other: form.genres.includes("other") ? form.genre_other.trim() : null,
    tags: tagsOf(form.tags),
    target_forms: form.target_forms,
    rigour: { logic: form.logic, setting: form.setting },
  };
}

export async function loadSettings(api: Api, id: string, signal?: AbortSignal) {
  const response = await api.GET("/api/projects/{project_id}/settings", {
    params: { path: { project_id: id } },
    signal,
  });
  if (!response.data) throw new Error("Missing settings document");
  return response.data;
}

export async function latestProject(api: Api, id: string) {
  const [project, settings] = await Promise.all([
    api.GET("/api/projects/{identifier}", {
      params: { path: { identifier: id } },
    }),
    loadSettings(api, id),
  ]);
  if (!project.data) throw new Error("Missing project");
  return projectFields(project.data, settings);
}

export async function writeProject(
  api: Api,
  id: string,
  edits: Partial<Edits<ProjectFields>>,
  compared?: ProjectFields,
  ownSave?: Partial<ProjectFields>,
) {
  return withProjectWrite(id, async () => {
    const latest = await latestProject(api, id);
    if (conflictingFields(latest, edits, compared, ownSave).length)
      throw revisionConflict();
    const next = applyEdits(latest, edits);
    const identityPatch = {
      ...(equal(latest.name, next.name) ? {} : { name: next.name }),
      ...(equal(latest.writing_language, next.writing_language)
        ? {}
        : { writing_language: next.writing_language }),
    };
    let confirmedIdentity = identity(latest);
    let confirmedDocument = settingsDocument(latest);
    if (Object.keys(identityPatch).length) {
      const { data } = await api.PATCH("/api/projects/{identifier}", {
        params: { path: { identifier: id } },
        body: identityPatch,
      });
      if (!data) throw new Error("Missing saved project");
      confirmedIdentity = data;
    }
    const nextDocument = settingsDocument(next);
    if (!equal(confirmedDocument, nextDocument)) {
      const { data } = await api.PUT("/api/projects/{project_id}/settings", {
        params: { path: { project_id: id } },
        body: nextDocument,
      });
      if (!data) throw new Error("Missing saved settings");
      confirmedDocument = data;
    }
    return projectFields(confirmedIdentity, confirmedDocument);
  });
}

export function ruleFields(rule: Rule): RuleFields {
  return { text: rule.text, applies_to: rule.applies_to };
}

export async function loadRules(
  api: Api,
  projectId: string,
  offset: number,
  deleted: boolean,
  signal?: AbortSignal,
  limit = pageSize + 1,
) {
  const { data } = await api.GET("/api/projects/{project_id}/rules", {
    params: {
      path: { project_id: projectId },
      query: { offset, deleted, limit },
    },
    signal,
  });
  if (!data) throw new Error("Missing project rules");
  return data;
}

export async function findRule(
  api: Api,
  projectId: string,
  ruleId: string,
  signal?: AbortSignal,
) {
  // There is no rule detail route. Stop scanning as soon as the rule is found.
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await loadRules(api, projectId, offset, false, signal, limit);
    const rule = page.find(({ id }) => id === ruleId);
    if (rule) return ruleFields(rule);
    if (page.length < limit) return null;
  }
}

export const emptyRule: RuleFields = { text: "", applies_to: null };

export async function createRule(
  api: Api,
  projectId: string,
  values: RuleFields,
) {
  const { data } = await api.POST("/api/projects/{project_id}/rules", {
    params: { path: { project_id: projectId } },
    body: values,
  });
  if (!data) throw new Error("Missing saved rule");
  return data;
}

export async function writeRule(
  api: Api,
  projectId: string,
  ruleId: string,
  edits: Partial<Edits<RuleFields>>,
  compared?: RuleFields,
  ownSave?: Partial<RuleFields>,
) {
  return withProjectWrite(projectId, async () => {
    const latest = await findRule(api, projectId, ruleId);
    if (!latest) throw new ApiError(404, "not_found", "Rule removed");
    if (conflictingFields(latest, edits, compared, ownSave).length)
      throw revisionConflict();
    const next = applyEdits(latest, edits);
    const body = {
      ...(equal(latest.text, next.text) ? {} : { text: next.text }),
      ...(equal(latest.applies_to, next.applies_to)
        ? {}
        : { applies_to: next.applies_to }),
    };
    if (!Object.keys(body).length) return latest;
    const { data } = await api.PATCH(
      "/api/projects/{project_id}/rules/{rule_id}",
      {
        params: { path: { project_id: projectId, rule_id: ruleId } },
        body,
      },
    );
    if (!data) throw new Error("Missing saved rule");
    return ruleFields(data);
  });
}
