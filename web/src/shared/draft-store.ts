import type { Api } from "../api/client";
import { ApiError } from "../api/errors";

export function isConfirmedDraftRefusal(error: unknown) {
  return (
    error instanceof ApiError &&
    (error.status === 422 || error.code === "revision_conflict")
  );
}

export type DraftScope = {
  accountId: string;
  projectId: string;
  resource: string;
  resourceId: string;
};

export type DraftValue =
  | string
  | number
  | boolean
  | null
  | readonly DraftValue[]
  | { [key: string]: DraftValue };
export type DraftFields = Record<string, DraftValue>;

export type Draft<Fields extends DraftFields = DraftFields> = {
  scope: DraftScope;
  tabId: string;
  revision: number;
  title: string;
  fields: Partial<Fields>;
  version: string;
  retryRequired: boolean;
};

type DraftWriter = (api: Api, draft: Draft) => Promise<void>;
const writers = new Map<string, DraftWriter>();

export function registerDraftWriter(resource: string, writer: DraftWriter) {
  writers.set(resource, writer);
}

const prefix = "inkstage:draft:v1:";
const tabKey = "inkstage:draft-tab";

function randomId() {
  return (
    crypto.randomUUID?.() ??
    Array.from(crypto.getRandomValues(new Uint8Array(16)), (value) =>
      value.toString(16).padStart(2, "0"),
    ).join("")
  );
}

function scopeKey(scope: DraftScope) {
  return [scope.accountId, scope.projectId, scope.resource, scope.resourceId]
    .map(encodeURIComponent)
    .join(":");
}

function draftKey(draft: Pick<Draft, "scope" | "tabId" | "revision">) {
  return `${prefix}${scopeKey(draft.scope)}:${draft.tabId}:${draft.revision}`;
}

function browserStorage(name: "localStorage" | "sessionStorage") {
  try {
    return window[name];
  } catch {
    return undefined;
  }
}

export class DraftStore {
  private readonly volatile = new Map<string, Draft>();
  private readonly removed = new Set<string>();
  private readonly retryRequired = new Map<string, boolean>();
  private readonly pending = new Map<
    string,
    { version: string; work: Promise<void> }
  >();

  constructor(
    readonly tabId: string,
    private readonly storage?: Storage,
  ) {}

  list(accountId: string, scope?: DraftScope): Draft[] {
    if (scope && scope.accountId !== accountId) return [];
    const search = scope
      ? `${prefix}${scopeKey(scope)}:`
      : `${prefix}${encodeURIComponent(accountId)}:`;
    const records = new Map<string, Draft>();
    try {
      for (let index = 0; index < (this.storage?.length ?? 0); index += 1) {
        const key = this.storage?.key(index);
        if (!key?.startsWith(search) || this.removed.has(key)) continue;
        const draft = this.read(key);
        if (draft) records.set(key, draft);
      }
    } catch {
      // Volatile drafts remain available when browser storage is blocked.
    }
    for (const [key, draft] of this.volatile) {
      if (key.startsWith(search)) records.set(key, draft);
    }
    return [...records.values()];
  }

  write<Fields extends DraftFields>(
    scope: DraftScope,
    revision: number,
    title: string,
    fields: Partial<Fields>,
    requireRetry = false,
  ): { draft: Draft<Fields>; stored: boolean } {
    const key = draftKey({ scope, tabId: this.tabId, revision });
    const draft = {
      scope,
      tabId: this.tabId,
      revision,
      title,
      fields,
      version: randomId(),
      retryRequired:
        requireRetry ||
        (this.retryRequired.get(key) ?? this.read(key)?.retryRequired ?? false),
    };
    return { draft, stored: this.persist(key, draft) };
  }

  isStored(draft: Draft): boolean {
    return !this.volatile.has(draftKey(draft));
  }

  discard(draft: Draft): boolean {
    const key = draftKey(draft);
    if (this.read(key)?.version !== draft.version) return false;
    this.volatile.delete(key);
    this.retryRequired.delete(key);
    try {
      this.storage?.removeItem(key);
    } catch {
      // The suppressed record is ignored for the rest of this document.
      this.removed.add(key);
    }
    return true;
  }

  async save(draft: Draft, write: () => Promise<void>): Promise<void> {
    const key = draftKey(draft);
    const active = this.pending.get(key);
    if (active?.version === draft.version) return active.work;
    if (active)
      throw new Error("A different version of this draft is being saved");
    if (this.read(key)?.version !== draft.version)
      throw new Error("Draft changed before save");
    // A reload after a sent write may leave its outcome unknown.
    this.persist(key, { ...draft, retryRequired: true });
    const work = Promise.resolve()
      .then(write)
      .then(() => {
        this.discard(draft);
      })
      .catch((error: unknown) => {
        if (isConfirmedDraftRefusal(error)) {
          const current = this.read(key);
          if (current) this.persist(key, { ...current, retryRequired: false });
        }
        throw error;
      })
      .finally(() => {
        this.pending.delete(key);
      });
    this.pending.set(key, { version: draft.version, work });
    return work;
  }

  async flush(accountId: string, api: Api): Promise<Draft[]> {
    const initial = this.list(accountId);
    await Promise.allSettled(
      initial.map(async (draft) => {
        const pending = this.pending.get(draftKey(draft));
        if (pending) return pending.work;
        const writer = writers.get(draft.scope.resource);
        if (draft.tabId === this.tabId && writer && !draft.retryRequired) {
          await this.save(draft, () => writer(api, draft));
        }
      }),
    );
    return this.list(accountId);
  }

  isUnsafe() {
    return this.volatile.size > 0 || this.pending.size > 0;
  }

  private read(key: string): Draft | undefined {
    const local = this.volatile.get(key);
    if (local || this.removed.has(key)) return local;
    try {
      const raw = this.storage?.getItem(key);
      if (!raw) return undefined;
      const draft = JSON.parse(raw) as Draft;
      if (draft.version && draft.fields && key === draftKey(draft))
        return draft;
    } catch {
      // An unreadable record is left untouched.
    }
  }

  private persist(key: string, draft: Draft): boolean {
    this.retryRequired.set(key, draft.retryRequired);
    this.removed.delete(key);
    try {
      if (this.storage) {
        this.storage.setItem(key, JSON.stringify(draft));
        this.volatile.delete(key);
        return true;
      }
    } catch {
      // Retain the exact text in memory and veto leaving until it is safe.
    }
    this.volatile.set(key, draft);
    return false;
  }
}

async function claimTabId() {
  const storage = browserStorage("sessionStorage");
  let remembered: string | null | undefined;
  try {
    remembered = storage?.getItem(tabKey);
  } catch {
    // A new identity keeps drafts isolated if session storage is blocked.
  }
  const fresh = randomId();
  function reserve(candidate: string) {
    return new Promise<boolean>((resolve) => {
      void navigator.locks
        .request(
          `inkstage:draft-tab:${candidate}`,
          { ifAvailable: true },
          (lock) => {
            resolve(Boolean(lock));
            // A copied sessionStorage id stays unavailable until its document closes.
            if (lock) return new Promise<void>(() => {});
          },
        )
        .catch(() => resolve(false));
    });
  }
  let id: string = fresh;
  let locked = false;
  if (navigator.locks) {
    if (remembered && (await reserve(remembered))) {
      id = remembered;
      locked = true;
    } else locked = await reserve(fresh);
  }
  try {
    if (locked) storage?.setItem(tabKey, id);
    else storage?.removeItem(tabKey);
  } catch {
    // The identity remains valid in this document.
  }
  return id;
}

let opening: Promise<DraftStore> | undefined;

export function getDraftStore() {
  opening ??= claimTabId().then((id) => {
    const store = new DraftStore(id, browserStorage("localStorage"));
    window.addEventListener("inkstage:before-asset-reload", (event) => {
      if (store.isUnsafe()) event.preventDefault();
    });
    window.addEventListener("beforeunload", (event) => {
      if (store.isUnsafe()) {
        event.preventDefault();
        event.returnValue = true;
      }
    });
    return store;
  });
  return opening;
}
