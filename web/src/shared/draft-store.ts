import type { Api } from "../api/client";
import { ApiError } from "../api/errors";

export function isConfirmedDraftRefusal(error: unknown) {
  return (
    error instanceof ApiError &&
    ((error.status >= 400 && error.status < 500 && error.status !== 408) ||
      error.code === "revision_conflict")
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
  failed?: true;
  lockedOwner?: true;
  manualOnly?: true;
  source?: DraftSource;
};

type DraftSource = Pick<
  Draft,
  "tabId" | "revision" | "version" | "lockedOwner"
>;

type ClosedOwner = <Result>(
  tabId: string,
  action: () => Result,
) => Promise<Result | undefined>;

type DraftWriter = (api: Api, draft: Draft) => Promise<void | number>;
const writers = new Map<string, DraftWriter>();

type DraftEvent =
  | {
      kind: "saved";
      draft: Draft;
      revision?: number;
      current?: Draft;
      previousVersion?: string;
    }
  | { kind: "remote"; draft: Draft; revision: number }
  | {
      kind: "written" | "failed" | "discarded" | "storage" | "rebased";
      draft: Draft;
    };

type DraftReceipt = Pick<Draft, "scope" | "tabId" | "revision">;

function sameValue(
  left: DraftValue | undefined,
  right: DraftValue | undefined,
) {
  return (
    Object.is(left, right) || JSON.stringify(left) === JSON.stringify(right)
  );
}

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

function editorKey(draft: Pick<Draft, "scope" | "tabId">) {
  return `${prefix}${scopeKey(draft.scope)}:${draft.tabId}`;
}

function draftKey(draft: Pick<Draft, "scope" | "tabId">) {
  return editorKey(draft) + ":latest";
}

function legacyKey(draft: Pick<Draft, "scope" | "tabId" | "revision">) {
  return `${editorKey(draft)}:${draft.revision}`;
}

function cleanupKey(scope: DraftScope, source: DraftSource) {
  return `inkstage:draft-cleanup:${scopeKey(scope)}:${source.tabId}`;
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
  private readonly status = new Map<
    string,
    Pick<Draft, "retryRequired" | "failed" | "source" | "manualOnly">
  >();
  private readonly listeners = new Set<(event: DraftEvent) => void>();
  private readonly cleanupReceipts = new Map<string, string>();
  private flushing = 0;
  private readonly revisionChanges = new Map<string, Promise<void>>();
  private readonly pending = new Map<
    string,
    { version: string; work: Promise<void> }
  >();

  constructor(
    readonly tabId: string,
    private readonly storage?: Storage,
    private readonly publishReceipt?: (receipt: DraftReceipt) => void,
    private readonly withClosedOwner?: ClosedOwner,
  ) {}

  subscribe(listener: (event: DraftEvent) => void, scope?: DraftScope) {
    const match = scope && scopeKey(scope);
    const receive = (event: DraftEvent) => {
      if (!match || scopeKey(event.draft.scope) === match) listener(event);
    };
    this.listeners.add(receive);
    return () => {
      this.listeners.delete(receive);
    };
  }

  private emit(event: DraftEvent) {
    for (const listener of this.listeners) listener(event);
  }

  list(accountId: string, scope?: DraftScope): Draft[] {
    if (scope && scope.accountId !== accountId) return [];
    const search = scope
      ? `${prefix}${scopeKey(scope)}:`
      : `${prefix}${encodeURIComponent(accountId)}:`;
    const records = new Map<string, Draft>();
    try {
      for (let index = 0; index < (this.storage?.length ?? 0); index += 1) {
        const key = this.storage?.key(index);
        if (!key?.startsWith(search)) continue;
        const draft = this.read(key);
        if (draft) records.set(key, draft);
      }
    } catch {
      // Volatile drafts remain available when browser storage is blocked.
    }
    for (const [key, draft] of this.volatile) {
      if (key.startsWith(search)) records.set(key, draft);
    }
    return [...records.entries()]
      .sort(
        ([left, a], [right, b]) =>
          Number(right.endsWith(":latest")) -
            Number(left.endsWith(":latest")) ||
          (left.endsWith(":latest") ? 0 : b.revision - a.revision),
      )
      .map(([, draft]) => draft);
  }

  write<Fields extends DraftFields>(
    scope: DraftScope,
    revision: number,
    title: string,
    fields: Partial<Fields>,
    requireRetry = false,
    source?: DraftSource,
    manualOnly = false,
  ): { draft: Draft<Fields>; stored: boolean } {
    const key = draftKey({ scope, tabId: this.tabId });
    const previous = this.status.get(key) ?? this.read(key);
    const origin = source ?? previous?.source;
    const draft: Draft<Fields> = {
      scope,
      tabId: this.tabId,
      revision,
      title,
      fields,
      version: randomId(),
      retryRequired: requireRetry || (previous?.retryRequired ?? false),
      ...(previous?.failed ? { failed: previous.failed } : {}),
      ...(this.withClosedOwner ? { lockedOwner: true as const } : {}),
      ...(manualOnly || previous?.manualOnly ? { manualOnly: true } : {}),
      ...(origin
        ? {
            source: {
              tabId: origin.tabId,
              version: origin.version,
              revision: origin.revision,
              lockedOwner: origin.lockedOwner,
            },
          }
        : {}),
    };
    const wasVolatile = this.volatile.has(key);
    const stored = this.persist(key, draft);
    if (wasVolatile === stored) this.emit({ kind: "storage", draft });
    else if (!previous) this.emit({ kind: "written", draft });
    return { draft, stored };
  }

  async owner(draft: Draft): Promise<"open" | "closed" | "unknown"> {
    if (draft.tabId === this.tabId) return "open";
    if (!this.withClosedOwner || !draft.lockedOwner) return "unknown";
    return (
      (await this.withClosedOwner(draft.tabId, () => {
        if (this.cleanupReceipt(draft.scope, draft) === draft.version)
          this.removeClosedVersion(draft.scope, draft);
        return "closed" as const;
      })) ?? "open"
    );
  }

  async discardClosed(
    scope: DraftScope,
    source: DraftSource,
  ): Promise<boolean> {
    if (
      source.tabId === this.tabId ||
      !source.lockedOwner ||
      !this.withClosedOwner
    )
      return false;
    return (
      (await this.withClosedOwner(source.tabId, () =>
        this.removeClosedVersion(scope, source),
      )) ?? false
    );
  }

  private removeClosedVersion(scope: DraftScope, source: DraftSource) {
    const version = { ...source, scope };
    for (const key of [draftKey(version), legacyKey(version)]) {
      const draft = this.read(key);
      if (draft?.version !== source.version) continue;
      if (!this.remove(key)) return false;
      this.clearCleanupReceipt(scope, source);
      this.emit({ kind: "discarded", draft });
      return true;
    }
    this.clearCleanupReceipt(scope, source);
    return false;
  }

  private cleanupReceipt(scope: DraftScope, source: DraftSource) {
    const key = cleanupKey(scope, source);
    try {
      return this.cleanupReceipts.get(key) ?? this.storage?.getItem(key);
    } catch {
      return this.cleanupReceipts.get(key);
    }
  }

  private clearCleanupReceipt(scope: DraftScope, source: DraftSource) {
    if (this.cleanupReceipt(scope, source) !== source.version) return;
    const key = cleanupKey(scope, source);
    this.cleanupReceipts.delete(key);
    try {
      this.storage?.removeItem(key);
    } catch {
      // The exact version check keeps an old receipt safe to retry.
    }
  }

  private async cleanConfirmedSource(scope: DraftScope, source: DraftSource) {
    if (
      !source.lockedOwner ||
      !this.withClosedOwner ||
      source.tabId === this.tabId
    )
      return;
    if (!this.findKey({ ...source, scope })) return;
    const key = cleanupKey(scope, source);
    this.cleanupReceipts.set(key, source.version);
    try {
      if (this.storage) {
        this.storage.setItem(key, source.version);
        this.cleanupReceipts.delete(key);
      }
    } catch {
      // This window can still retry cleanup when it checks ownership again.
    }
    await this.discardClosed(scope, source);
  }

  isStored(draft: Draft): boolean {
    return !this.volatile.has(draftKey(draft));
  }

  has(draft: Draft): boolean {
    return Boolean(this.findKey(draft));
  }

  discard(draft: Draft): boolean {
    if (draft.tabId !== this.tabId || this.pending.has(editorKey(draft)))
      return false;
    const key = this.findKey(draft);
    if (!key || !this.remove(key)) return false;
    this.emit({ kind: "discarded", draft });
    return true;
  }

  private remove(key: string) {
    try {
      this.storage?.removeItem(key);
    } catch {
      return false;
    }
    this.volatile.delete(key);
    this.status.delete(key);
    return true;
  }

  private findKey(
    draft: Pick<Draft, "scope" | "tabId" | "version" | "revision">,
  ) {
    return [draftKey(draft), legacyKey(draft)].find(
      (key) => this.read(key)?.version === draft.version,
    );
  }

  /** Reconcile a write whose exact submitted fields have been verified by a read. */
  acknowledge(draft: Draft, revision: number): boolean {
    if (draft.tabId !== this.tabId || this.pending.has(editorKey(draft)))
      return false;
    const key = this.findKey(draft);
    if (!key) return false;
    this.complete(draft, key, revision);
    const cleared = !this.findKey(draft);
    if (cleared && draft.source)
      void this.cleanConfirmedSource(draft.scope, draft.source);
    return cleared;
  }

  receiveReceipt(receipt: DraftReceipt) {
    if (
      !this.listeners.size ||
      !receipt?.scope ||
      receipt.tabId === this.tabId ||
      receipt.revision <= 0
    )
      return;
    const draft = this.list(receipt.scope.accountId, receipt.scope).find(
      ({ tabId }) => tabId === this.tabId,
    );
    if (draft && draft.revision < receipt.revision)
      this.emit({ kind: "remote", draft, revision: receipt.revision });
  }

  private complete(draft: Draft, key: string, revision?: number) {
    if (this.read(key)?.version === draft.version) this.remove(key);
    const latestKey = draftKey(draft);
    let current = this.read(latestKey);
    const previousVersion = current?.version;
    if (current && current.version !== draft.version) {
      if (revision !== undefined && current.revision === draft.revision) {
        const fields = Object.fromEntries(
          Object.entries(current.fields).filter(
            ([name, value]) => !sameValue(draft.fields[name], value),
          ),
        );
        if (Object.keys(fields).length === 0 && this.remove(latestKey))
          current = undefined;
        else {
          current = {
            ...current,
            fields,
            revision,
            retryRequired: false,
            failed: undefined,
          };
          this.persist(latestKey, current);
        }
      } else if (current.retryRequired && !current.failed) {
        current = { ...current, retryRequired: false };
        this.persist(latestKey, current);
      }
    }
    this.emit({ kind: "saved", draft, revision, current, previousVersion });
  }

  async save(draft: Draft, write: () => Promise<void | number>): Promise<void> {
    if (draft.tabId !== this.tabId)
      throw new Error("Open this draft as a copy before saving it");
    const owner = editorKey(draft);
    if (this.revisionChanges.has(owner))
      throw new Error("A structural write is in progress for this draft");
    const active = this.pending.get(owner);
    if (active?.version === draft.version) return active.work;
    if (active)
      throw new Error("A different version of this draft is being saved");
    const key = this.findKey(draft);
    if (!key) throw new Error("Draft changed before save");
    // A reload after a sent write may leave its outcome unknown.
    this.persist(key, { ...draft, retryRequired: true });
    const work = Promise.resolve()
      .then(write)
      .then(async (revision) => {
        const confirmed = typeof revision === "number" ? revision : undefined;
        this.complete(draft, key, confirmed);
        if (draft.source)
          await this.cleanConfirmedSource(draft.scope, draft.source);
        if (confirmed !== undefined && confirmed > 0) {
          try {
            this.publishReceipt?.({
              scope: draft.scope,
              tabId: this.tabId,
              revision: confirmed,
            });
          } catch {
            // The confirmation is valid even if another window cannot receive it.
          }
        }
      })
      .catch((error: unknown) => {
        const latestKey = draftKey(draft);
        const failureKey = this.read(latestKey) ? latestKey : key;
        const current = this.read(failureKey);
        if (current) {
          const failed = {
            ...current,
            failed: true as const,
            retryRequired: !isConfirmedDraftRefusal(error),
          };
          this.persist(failureKey, failed);
          this.emit({ kind: "failed", draft: failed });
        }
        throw error;
      })
      .finally(() => {
        this.pending.delete(owner);
      });
    this.pending.set(owner, { version: draft.version, work });
    return work;
  }

  async waitForSave(scope: DraftScope) {
    await this.pending.get(editorKey({ scope, tabId: this.tabId }))?.work;
  }

  pendingRevisionChange(scope: DraftScope) {
    return this.revisionChanges.get(editorKey({ scope, tabId: this.tabId }));
  }

  /** Preserve edits made while a revision-checked structural write is in flight. */
  async changeRevision<T extends { revision: number }>(
    scope: DraftScope,
    revision: number,
    change: () => Promise<T>,
  ): Promise<T> {
    const owner = editorKey({ scope, tabId: this.tabId });
    if (this.pending.has(owner) || this.revisionChanges.has(owner))
      throw new Error("A write is in progress for this draft");
    const work = Promise.resolve()
      .then(change)
      .then((confirmed) => {
        const key = draftKey({ scope, tabId: this.tabId });
        const draft = this.read(key);
        // A confirmed move at the draft's base revision proves an earlier
        // unknown save did not advance that revision. Keep explicit retry required.
        if (
          confirmed.revision > revision &&
          draft?.revision === revision &&
          (!draft.failed || draft.retryRequired)
        ) {
          const rebased = { ...draft, revision: confirmed.revision };
          this.persist(key, rebased);
          this.emit({ kind: "rebased", draft: rebased });
        }
        return confirmed;
      })
      .finally(() => this.revisionChanges.delete(owner));
    this.revisionChanges.set(
      owner,
      work.then(
        () => {},
        () => {},
      ),
    );
    return work;
  }

  async flush(accountId: string, api: Api): Promise<Draft[]> {
    this.flushing += 1;
    try {
      const initial = this.list(accountId).filter(
        ({ tabId }) => tabId === this.tabId,
      );
      const visited = new Set<string>();
      await Promise.allSettled(
        initial.map(async (draft) => {
          const owner = editorKey(draft);
          if (visited.has(owner)) return;
          visited.add(owner);
          const pending = this.pending.get(owner);
          if (pending) return pending.work;
          const change = this.pendingRevisionChange(draft.scope);
          if (change) {
            await change;
            const saving = this.pending.get(owner);
            if (saving) return saving.work;
          }
          const latest = change ? this.read(draftKey(draft)) : draft;
          const writer = writers.get(draft.scope.resource);
          if (
            writer &&
            latest &&
            !latest.manualOnly &&
            !latest.retryRequired &&
            !latest.failed
          ) {
            await this.save(latest, () => writer(api, latest));
          }
        }),
      );
      return this.list(accountId).filter(({ tabId }) => tabId === this.tabId);
    } finally {
      this.flushing -= 1;
    }
  }

  isFlushing() {
    return this.flushing > 0;
  }

  isUnsafe() {
    return (
      this.volatile.size > 0 ||
      this.pending.size > 0 ||
      this.revisionChanges.size > 0
    );
  }

  private read(key: string): Draft | undefined {
    const local = this.volatile.get(key);
    if (local) return local;
    try {
      const raw = this.storage?.getItem(key);
      if (!raw) return undefined;
      const draft = JSON.parse(raw) as Draft;
      if (
        draft.version &&
        draft.fields &&
        (key === draftKey(draft) || key === legacyKey(draft))
      )
        return draft;
    } catch {
      // An unreadable record is left untouched.
    }
  }

  private persist(key: string, draft: Draft): boolean {
    this.status.set(key, {
      retryRequired: draft.retryRequired,
      failed: draft.failed,
      source: draft.source,
      manualOnly: draft.manualOnly,
    });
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
  return { id, locked };
}

const withClosedOwner: ClosedOwner = async (id, action) => {
  try {
    return await navigator.locks.request(
      `inkstage:draft-tab:${id}`,
      // Probes and exact-version cleanup can run together. The editor's
      // exclusive ownership still prevents either from touching a live draft.
      { ifAvailable: true, mode: "shared" },
      (lock) => (lock ? action() : undefined),
    );
  } catch {
    return undefined;
  }
};

let opening: Promise<DraftStore> | undefined;

export function getDraftStore() {
  opening ??= claimTabId().then(({ id, locked }) => {
    const channel =
      typeof window.BroadcastChannel === "function"
        ? new window.BroadcastChannel("inkstage:draft-receipts")
        : undefined;
    const store = new DraftStore(
      id,
      browserStorage("localStorage"),
      (receipt) => channel?.postMessage(receipt),
      locked ? withClosedOwner : undefined,
    );
    channel?.addEventListener(
      "message",
      (event: MessageEvent<DraftReceipt>) => {
        store.receiveReceipt(event.data);
      },
    );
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
