import type { Api } from "../../api/client";
import type { components } from "../../api/schema";
import type { Draft, DraftValue } from "../../shared/draft-store";
import { registerDraftWriter } from "../../shared/draft-store";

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

export type Change<T extends DraftValue> = { before: T; after: T };

export class SettingsConflict extends Error {
  constructor(readonly latest: ProjectFields) {
    super("Project settings changed");
  }
}

export class RuleConflict extends Error {
  constructor(readonly latest: RuleFields | null) {
    super("Project rule changed");
  }
}

export function settingsPath(id: string, ruleId?: string) {
  const base = `/p/${id}/settings`;
  return ruleId ? `${base}/${ruleId}` : base;
}

export function equal(left: DraftValue, right: DraftValue) {
  return JSON.stringify(left) === JSON.stringify(right);
}

export function hasText(value: string, limit: number) {
  return Boolean(value.trim()) && Array.from(value).length <= limit;
}

export function validProject(form: ProjectFields) {
  return (
    hasText(form.name, 200) &&
    hasText(form.writing_language, 255) &&
    Array.from(form.theme).length <= 4000 &&
    form.genres.length <= 5 &&
    (!form.genres.includes("other") || hasText(form.genre_other, 100)) &&
    tagsOf(form.tags).length <= 20 &&
    tagsOf(form.tags).every((tag) => hasText(tag, 50))
  );
}

function tagsOf(text: string) {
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

function document(form: ProjectFields): Settings {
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

async function latestProject(api: Api, id: string) {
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
  change: Change<ProjectFields>,
  compared?: ProjectFields,
) {
  const { before, after } = change;
  const latest = await latestProject(api, id);
  const known = compared ?? before;
  const currentIdentity = identity(latest);
  const currentDocument = document(latest);
  const identityChanged = !equal(identity(before), identity(after));
  const documentChanged = !equal(document(before), document(after));
  const writeIdentity =
    identityChanged && !equal(currentIdentity, identity(after));
  const writeDocument =
    documentChanged && !equal(currentDocument, document(after));
  if (
    (writeIdentity && !equal(currentIdentity, identity(known))) ||
    (writeDocument && !equal(currentDocument, document(known)))
  ) {
    throw new SettingsConflict(latest);
  }
  let confirmedIdentity = currentIdentity;
  let confirmedDocument = currentDocument;
  if (writeIdentity) {
    const { data } = await api.PATCH("/api/projects/{identifier}", {
      params: { path: { identifier: id } },
      body: identity(after),
    });
    if (!data) throw new Error("Missing saved project");
    confirmedIdentity = data;
  }
  if (writeDocument) {
    const { data } = await api.PUT("/api/projects/{project_id}/settings", {
      params: { path: { project_id: id } },
      body: document(after),
    });
    if (!data) throw new Error("Missing saved settings");
    confirmedDocument = data;
  }
  return projectFields(confirmedIdentity, confirmedDocument);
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

export async function findRule(api: Api, projectId: string, ruleId: string) {
  // There is no rule detail route. Stop scanning as soon as the rule is found.
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await loadRules(
      api,
      projectId,
      offset,
      false,
      undefined,
      limit,
    );
    const rule = page.find(({ id }) => id === ruleId);
    if (rule) return ruleFields(rule);
    if (page.length < limit) return null;
  }
}

export async function writeRule(
  api: Api,
  projectId: string,
  ruleId: string,
  change: Change<RuleFields>,
  compared?: RuleFields,
) {
  if (ruleId === newRuleId) {
    await api.POST("/api/projects/{project_id}/rules", {
      params: { path: { project_id: projectId } },
      body: change.after,
    });
    return;
  }
  const latest = await findRule(api, projectId, ruleId);
  if (latest && equal(latest, change.after)) return;
  if (!latest || !equal(latest, compared ?? change.before))
    throw new RuleConflict(latest);
  await api.PATCH("/api/projects/{project_id}/rules/{rule_id}", {
    params: { path: { project_id: projectId, rule_id: ruleId } },
    body: change.after,
  });
}

export function readChange<T extends DraftValue>(draft: Draft<Change<T>>) {
  const { before, after } = draft.fields;
  if (before === undefined || after === undefined)
    throw new Error("Incomplete settings draft");
  return { before, after };
}

export function registerSettingsWriters() {
  registerDraftWriter(settingsResource, async (api, draft) => {
    const change = readChange(draft as Draft<Change<ProjectFields>>);
    if (!validProject(change.after)) throw new Error("Invalid settings draft");
    await writeProject(api, draft.scope.projectId, change);
  });
  registerDraftWriter(ruleResource, async (api, draft) => {
    const change = readChange(draft as Draft<Change<RuleFields>>);
    if (!hasText(change.after.text, 500)) throw new Error("Invalid rule draft");
    await writeRule(api, draft.scope.projectId, draft.scope.resourceId, change);
  });
}
