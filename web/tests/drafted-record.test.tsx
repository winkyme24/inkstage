// @vitest-environment jsdom
import { QueryClient } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { Api } from "../src/api/client";
import { ApiError } from "../src/api/errors";
import { initializeI18n } from "../src/locales/i18n";
import { DraftStore, registerDraftWriter } from "../src/shared/draft-store";
import type { Draft } from "../src/shared/draft-store";
import {
  cacheConfirmedRecord,
  keepNewestRevision,
} from "../src/shared/record-cache";
import { useDraftedRecord } from "../src/shared/useDraftedRecord";

const scope = {
  accountId: "sample-account",
  projectId: "sample-project",
  resource: "draft-model",
  resourceId: "sample-resource",
};

function backingStorage() {
  const values = new Map<string, string>();
  return () => {
    let refused = false;
    const storage: Storage = {
      get length() {
        return values.size;
      },
      getItem: (key) => values.get(key) ?? null,
      key: (index) => [...values.keys()][index] ?? null,
      setItem(key, value) {
        if (refused) throw new Error("Storage refused");
        values.set(key, value);
      },
      removeItem: (key) => {
        values.delete(key);
      },
      clear: () => values.clear(),
    };
    return {
      storage,
      refuse: (next: boolean) => {
        refused = next;
      },
    };
  };
}

function random(seed: number) {
  let state = seed;
  return (max: number) => {
    state = (Math.imul(state, 1_664_525) + 1_013_904_223) >>> 0;
    return (state >>> 8) % max;
  };
}

type Fields = { body: string };
type RecordValue = Fields & { revision: number };
const snapshot = { body: "Server text", revision: 1 };
const fields = ({ body }: RecordValue) => ({ body });
const revision = (value: RecordValue) => value.revision;
const unusedApi = {} as Api;

function editor(
  store: DraftStore,
  load: () => Promise<RecordValue>,
  write: (draft: Draft<Fields>, conflict?: RecordValue) => Promise<RecordValue>,
  record = snapshot,
  options: {
    versioned?: boolean;
    automatic?: boolean;
    missingIsDeleted?: boolean;
  } = {},
) {
  return renderHook(
    ({ incoming }: { incoming: RecordValue }) =>
      useDraftedRecord({
        store,
        scope,
        record: incoming,
        fields,
        revision,
        load,
        write,
        automatic: false,
        ...options,
        title: () => "Sample",
        merge: (previous, changes, confirmed) => ({
          ...previous,
          ...changes,
          revision: confirmed ?? previous.revision,
        }),
      }),
    { initialProps: { incoming: record } },
  );
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((ok, fail) => {
    resolve = ok;
    reject = fail;
  });
  return { promise, resolve, reject };
}

it("stages an undo against its own confirmed save before React renders it", async () => {
  await initializeI18n("en");
  const store = new DraftStore("sample-tab", backingStorage()().storage);
  const first = deferred<RecordValue>();
  const inserted = { body: "Server text with a paragraph", revision: 2 };
  const write = vi.fn<(draft: Draft<Fields>) => Promise<RecordValue>>();
  write.mockImplementationOnce(() => first.promise);
  write.mockResolvedValueOnce({ ...snapshot, revision: 3 });
  const view = editor(store, async () => inserted, write);
  act(() => view.result.current.update("body", inserted.body));
  const beforeConfirmation = view.result.current;
  await act(async () => {
    const saving = beforeConfirmation.save();
    first.resolve(inserted);
    expect(await saving).toBe(true);
    beforeConfirmation.update("body", snapshot.body);
    expect(await beforeConfirmation.save()).toBe(true);
  });
  expect(write.mock.calls.map(([draft]) => draft.revision)).toEqual([1, 2]);
  expect(view.result.current.values.body).toBe(snapshot.body);
});

it("shows the fetched record when a sign-out save was confirmed through the store", async () => {
  await initializeI18n("en");
  const store = new DraftStore("sample-tab", backingStorage()().storage);
  const fromAnotherWindow = {
    body: "New text from another window",
    revision: 3,
  };
  let server = fromAnotherWindow;
  registerDraftWriter(scope.resource, async () => 2);
  const write = vi.fn(async (draft: Draft<Fields>) => {
    if (draft.revision !== server.revision)
      throw new ApiError(409, "revision_conflict", "Conflict");
    server = { body: draft.fields.body!, revision: server.revision + 1 };
    return server;
  });
  const view = editor(store, async () => server, write, snapshot, {
    automatic: true,
  });
  act(() => view.result.current.update("body", "Text saved at sign-out"));
  await act(async () => {
    expect(await store.flush(scope.accountId, unusedApi)).toEqual([]);
    expect(await view.result.current.flushDraft()).toEqual({
      status: "confirmed",
      record: fromAnotherWindow,
    });
  });
  expect(view.result.current.base).toEqual(fromAnotherWindow);
  expect(view.result.current.values.body).toBe(fromAnotherWindow.body);

  const latest = { body: "Another edit", revision: 4 };
  server = latest;
  act(() => view.result.current.update("body", "Local edit"));
  await act(async () => {
    expect(await view.result.current.save()).toBe(false);
  });
  expect(view.result.current.conflict.current).toEqual(latest);
  expect(view.result.current.conflict.open).toBe(true);
  expect(server).toEqual(latest);
  view.unmount();
});

it("keeps the latest confirmation when an older record arrives or a draft is discarded", async () => {
  await initializeI18n("en");
  const store = new DraftStore("sample-tab", backingStorage()().storage);
  const confirmed = { body: "Saved text", revision: 3 };
  const stale = { body: "Slow response", revision: 2 };
  const view = editor(
    store,
    async () => stale,
    async () => confirmed,
  );
  act(() => view.result.current.update("body", confirmed.body));
  await act(async () => {
    expect(await view.result.current.save()).toBe(true);
  });
  view.rerender({ incoming: stale });
  expect(view.result.current.values.body).toBe(confirmed.body);
  expect(view.result.current.status.state).toBe("saved");
  act(() => {
    view.result.current.update("body", "Temporary typing");
    view.result.current.discard();
  });
  expect(view.result.current.values.body).toBe(confirmed.body);
  const newer = { body: "Saved in another window", revision: 4 };
  view.rerender({ incoming: newer });
  expect(view.result.current.values.body).toBe(newer.body);
  view.rerender({ incoming: confirmed });
  expect(view.result.current.values.body).toBe(newer.body);
});

it("keeps a higher revision in the cache and accepts a subsequent newer read", async () => {
  const cache = new QueryClient();
  const queryKey = ["sample-versioned"];
  const old = deferred<RecordValue>();
  const current = { body: "Confirmed", revision: 3 };
  const waiting = cache.fetchQuery({
    queryKey,
    queryFn: () => old.promise,
    structuralSharing: keepNewestRevision,
  });
  cache.setQueryData(queryKey, current);
  old.resolve(snapshot);
  await waiting;
  expect(cache.getQueryData(queryKey)).toEqual(current);
  const next = { body: "Updated elsewhere", revision: 4 };
  await cache.fetchQuery({
    queryKey,
    queryFn: async () => next,
    structuralSharing: keepNewestRevision,
  });
  expect(cache.getQueryData(queryKey)).toEqual(next);
});

it("drops an unversioned read already running at confirmation and keeps later reads", async () => {
  const cache = new QueryClient();
  const queryKey = ["sample-unversioned"];
  const old = deferred<string>();
  const waiting = cache.fetchQuery({ queryKey, queryFn: () => old.promise });
  const completed = waiting.catch(() => undefined);
  cacheConfirmedRecord(cache, queryKey, "Saved");
  old.resolve("Before the save");
  await old.promise;
  await completed;
  expect(cache.getQueryData(queryKey)).toBe("Saved");
  await cache.fetchQuery({ queryKey, queryFn: async () => "Saved elsewhere" });
  expect(cache.getQueryData(queryKey)).toBe("Saved elsewhere");
});

function own(store: DraftStore) {
  return store
    .list(scope.accountId, scope)
    .find(({ tabId }) => tabId === store.tabId);
}

function makeSlot(
  id: string,
  local: ReturnType<ReturnType<typeof backingStorage>>,
  load: () => Promise<RecordValue>,
) {
  let request: ReturnType<typeof deferred<RecordValue>> | undefined;
  let store = new DraftStore(id, local.storage);
  let view = editor(store, load, () => request!.promise);
  return {
    local,
    get store() {
      return store;
    },
    get hook() {
      return view.result.current;
    },
    body: undefined as string | undefined,
    denied: false,
    signedIn: true,
    pending: undefined as
      undefined | { submitted: Draft; worked: Promise<boolean> },
    start(submitted: Draft) {
      request = deferred<RecordValue>();
      this.pending = { submitted, worked: this.hook.save() };
    },
    settle(result: RecordValue | Error) {
      if (result instanceof Error) request!.reject(result);
      else request!.resolve(result);
      return this.pending!.worked;
    },
    close() {
      view.unmount();
    },
    reopen() {
      store = new DraftStore(id, local.storage);
      view = editor(store, load, () => request!.promise);
    },
  };
}

it("keeps the model text through randomized edits, conflicts and window changes at the hook", async () => {
  await initializeI18n("en");
  const covered = new Set<string>();
  for (let seed = 1; seed <= 40; seed++) {
    const choose = random(seed);
    const makeLocal = backingStorage();
    let server = { ...snapshot };
    const load = async () => server;
    const slots = [
      makeSlot("a", makeLocal(), load),
      makeSlot("b", makeLocal(), load),
    ];
    for (let step = 0; step < 60; step++) {
      const slot = slots[choose(slots.length)]!;
      const draft = own(slot.store);
      const operation = choose(9);
      await act(async () => {
        if (operation <= 1 && slot.signedIn) {
          covered.add("type");
          slot.body = (slot.body ?? "") + ` Sample ${seed}-${step}.`;
          slot.hook.update("body", slot.body);
        } else if (
          operation === 2 &&
          draft &&
          !draft.failed &&
          !draft.retryRequired &&
          !slot.pending &&
          slot.signedIn
        ) {
          covered.add("slow");
          slot.start(draft);
        } else if (operation === 3 && slot.pending) {
          const { submitted } = slot.pending;
          const outcome = choose(4);
          const canConfirm = submitted.revision === server.revision;
          if (outcome <= 1 && canConfirm) {
            server = {
              body: String(submitted.fields.body),
              revision: server.revision + 1,
            };
            covered.add(outcome === 0 ? "success" : "unknown committed");
            await slot.settle(
              outcome === 0 ? server : new ApiError(0, "network", "Unknown"),
            );
            if (slot.body === server.body) slot.body = undefined;
          } else {
            covered.add(outcome === 3 ? "refusal" : "conflict");
            await slot.settle(
              outcome === 3
                ? new ApiError(422, "validation_error", "Refused")
                : new ApiError(409, "revision_conflict", "Conflict"),
            );
          }
          slot.pending = undefined;
        } else if (operation === 4 && draft && slot.signedIn && !slot.pending) {
          covered.add("discard");
          expect(slot.hook.discard(server)).toBe(true);
          slot.body = undefined;
        } else if (operation === 5 && !slot.store.isUnsafe() && !slot.pending) {
          covered.add(slot.signedIn ? "leave" : "reopen");
          if (slot.signedIn) slot.close();
          else slot.reopen();
          slot.signedIn = !slot.signedIn;
        } else if (operation === 6 && slots.length < 4) {
          covered.add("duplicate");
          slots.push(makeSlot(`dup-${slots.length}`, makeLocal(), load));
        } else if (operation === 7 && slot.signedIn && !draft) {
          const source = slots.find(
            (entry) => entry !== slot && own(entry.store),
          );
          const incoming = source && own(source.store);
          if (
            incoming &&
            incoming.fields.body !== undefined &&
            slot.store.has(incoming)
          ) {
            covered.add("copy");
            slot.hook.recovery.openDraft(incoming as Draft<Fields>);
            slot.body = String(incoming.fields.body);
          }
        } else if (operation === 8) {
          covered.add("storage refusal");
          slot.denied = !slot.denied;
          slot.local.refuse(slot.denied);
        }
      });
      for (const window of slots) {
        expect(
          own(window.store)?.fields.body,
          `seed ${seed}, step ${step}, operation ${operation}, ${window.store.tabId}`,
        ).toBe(window.body);
        expect(window.store.list("another-account", scope)).toEqual([]);
        if (window.signedIn && window.body !== undefined)
          expect(window.hook.values.body).toBe(window.body);
      }
    }
    await act(async () => {
      for (const slot of slots) {
        if (slot.pending)
          await slot.settle(new ApiError(422, "validation_error", "Refused"));
        if (slot.signedIn) slot.close();
      }
    });
  }
  expect([...covered].sort()).toEqual(
    [
      "conflict",
      "copy",
      "discard",
      "duplicate",
      "leave",
      "refusal",
      "reopen",
      "slow",
      "storage refusal",
      "success",
      "type",
      "unknown committed",
    ].sort(),
  );
}, 30_000);

it("keeps a staged empty record through cancel and skips explicit drafts at sign-out", async () => {
  await initializeI18n("en");
  const storage = backingStorage()().storage;
  const store = new DraftStore("current", storage);
  const write = vi.fn(async () => ({ body: "", revision: 0 }));
  const flushWrite = vi.fn();
  registerDraftWriter(scope.resource, flushWrite);
  const record = { body: "", revision: 0 };
  const view = editor(store, async () => record, write, record, {
    versioned: false,
  });
  act(() => view.result.current.stage({}));
  expect(view.result.current.draft?.fields).toEqual({});
  act(() => expect(view.result.current.cancel.request()).toBe(false));
  expect(view.result.current.cancel.open).toBe(true);
  await store.flush(scope.accountId, unusedApi);
  expect(flushWrite).not.toHaveBeenCalled();
  view.unmount();
  expect(write).not.toHaveBeenCalled();
  const reopened = editor(store, async () => record, write, record, {
    versioned: false,
  });
  expect(reopened.result.current.draft?.fields).toEqual({});
  await act(async () =>
    expect(await reopened.result.current.save()).toBe(true),
  );
  expect(write).toHaveBeenCalledTimes(1);
  expect(own(store)).toBeUndefined();
  reopened.unmount();
});

it("does not repeat an unversioned write whose outcome is unknown", async () => {
  await initializeI18n("en");
  const record = { body: "", revision: 0 };
  const store = new DraftStore("current", backingStorage()().storage);
  const write = vi.fn(async () => {
    throw new ApiError(0, "network", "Unknown");
  });
  const view = editor(store, async () => record, write, record, {
    versioned: false,
  });
  act(() =>
    view.result.current.update("body", "Unsure whether this was saved."),
  );
  await act(async () => expect(await view.result.current.save()).toBe(false));
  await act(async () => expect(await view.result.current.save()).toBe(false));
  expect(write).toHaveBeenCalledTimes(1);
  expect(view.result.current.values.body).toBe(
    "Unsure whether this was saved.",
  );
  view.unmount();
});

it.each([401, 404])(
  "keeps refused manual creation retryable after HTTP %s",
  async (status) => {
    await initializeI18n("en");
    const record = { body: "", revision: 0 };
    const store = new DraftStore("current", backingStorage()().storage);
    const saved = { body: "New text", revision: 1 };
    const write = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError(status, "refused", "Creation refused"),
      )
      .mockResolvedValueOnce(saved);
    const options = { versioned: false, missingIsDeleted: false };
    const first = editor(store, async () => record, write, record, options);
    act(() => first.result.current.update("body", saved.body));
    await act(async () => {
      expect(await first.result.current.flushDraft()).toEqual({
        status: "unsaved",
        reason: "failed",
      });
    });
    expect(first.result.current.status).toMatchObject({
      state: "failed",
      reason: "Creation refused",
    });
    first.unmount();

    const reopened = editor(store, async () => record, write, record, options);
    expect(reopened.result.current.draft?.retryRequired).toBe(false);
    expect(reopened.result.current.values.body).toBe(saved.body);
    await act(async () => {
      expect(await reopened.result.current.flushDraft()).toEqual({
        status: "confirmed",
        record: saved,
      });
    });
    expect(write).toHaveBeenCalledTimes(2);
  },
);

it("still offers a conflict when an unversioned adapter detects a changed record", async () => {
  await initializeI18n("en");
  const record = { body: "Original settings", revision: 0 };
  const latest = { body: "Changed elsewhere", revision: 0 };
  const store = new DraftStore("current", backingStorage()().storage);
  const write = vi.fn(async () => {
    throw new ApiError(409, "revision_conflict", "Conflict");
  });
  const view = editor(store, async () => latest, write, record, {
    versioned: false,
  });
  act(() => view.result.current.update("body", "Mine"));
  await act(async () =>
    expect(await view.result.current.flushDraft()).toEqual({
      status: "unsaved",
      reason: "conflict",
    }),
  );
  expect(view.result.current.conflict.current).toEqual(latest);
  act(() => view.result.current.conflict.close());
  expect(view.result.current.conflict.open).toBe(false);
  await act(async () => expect(await view.result.current.save()).toBe(false));
  expect(view.result.current.conflict.open).toBe(true);
  expect(write).toHaveBeenCalledTimes(1);
  view.unmount();
});

it("lets prose archive a long draft and keep the confirmed server record", async () => {
  await initializeI18n("en");
  const store = new DraftStore("current", backingStorage()().storage);
  const current = { body: "New server text", revision: 2 };
  const write = vi.fn(async () => {
    throw new ApiError(409, "revision_conflict", "Conflict");
  });
  const text = "x".repeat(30_000);
  const archive = vi.fn(async (draft: Draft<Fields>) => {
    expect(draft.fields.body).toBe(text);
    return current;
  });
  const view = editor(store, async () => current, write);
  act(() => view.result.current.update("body", text));
  await act(async () => expect(await view.result.current.save()).toBe(false));
  expect(view.result.current.conflict.current).toEqual(current);
  await act(async () =>
    expect(await view.result.current.conflict.resolve(archive)).toBe(true),
  );
  expect(archive).toHaveBeenCalledTimes(1);
  expect(view.result.current.values.body).toBe(current.body);
  expect(own(store)).toBeUndefined();
  view.unmount();
});

it("retries a versioned draft safely at revision zero and returns the record", async () => {
  await initializeI18n("en");
  const record = { body: "", revision: 0 };
  const saved = { body: "First scene draft", revision: 1 };
  const store = new DraftStore("current", backingStorage()().storage);
  const write = vi
    .fn()
    .mockRejectedValueOnce(new ApiError(0, "network", "Unknown"))
    .mockResolvedValueOnce(saved);
  const view = editor(store, async () => record, write, record);
  act(() => view.result.current.update("body", saved.body));
  await act(async () =>
    expect(await view.result.current.flushDraft()).toEqual({
      status: "unsaved",
      reason: "unknown",
    }),
  );
  await act(async () =>
    expect(await view.result.current.flushDraft()).toEqual({
      status: "confirmed",
      record: saved,
    }),
  );
  expect(write.mock.calls.map(([draft]) => draft.revision)).toEqual([0, 0]);
  view.unmount();
});

it("waits for the active save and confirms the newer text before returning", async () => {
  await initializeI18n("en");
  const store = new DraftStore("current", backingStorage()().storage);
  const first = deferred<RecordValue>();
  const saved = { body: "Latest text", revision: 3 };
  const write = vi
    .fn()
    .mockReturnValueOnce(first.promise)
    .mockResolvedValueOnce(saved);
  const view = editor(store, async () => snapshot, write);
  act(() => view.result.current.update("body", "First text"));
  await act(async () => {
    void view.result.current.save();
    view.result.current.update("body", saved.body);
    const confirmed = view.result.current.flushDraft();
    await Promise.resolve();
    expect(write).toHaveBeenCalledTimes(1);
    first.resolve({ body: "First text", revision: 2 });
    expect(await confirmed).toEqual({ status: "confirmed", record: saved });
  });
  expect(write.mock.calls.map(([draft]) => draft.revision)).toEqual([1, 2]);
  view.unmount();
});

it("reads the confirmed record when a different writer reports only its revision", async () => {
  await initializeI18n("en");
  const store = new DraftStore("current", backingStorage()().storage);
  const server = { body: "Normalized server text", revision: 2 };
  const load = vi.fn(async () => server);
  const write = vi.fn();
  const view = editor(store, load, write);
  act(() => view.result.current.update("body", "Unnormalized text"));
  await act(async () => {
    const saved = store.save(own(store)!, async () => server.revision);
    const result = view.result.current.flushDraft();
    await saved;
    expect(await result).toEqual({ status: "confirmed", record: server });
  });
  expect(write).not.toHaveBeenCalled();
  expect(load).toHaveBeenCalledTimes(1);
  view.unmount();
});

it("resumes autosave after an open dialog closes without another edit", async () => {
  await initializeI18n("en");
  vi.useFakeTimers();
  const modal = document.createElement("div");
  modal.setAttribute("aria-modal", "true");
  document.body.append(modal);
  const store = new DraftStore("current", backingStorage()().storage);
  const write = vi.fn(async () => ({ body: "Waiting text", revision: 2 }));
  const view = editor(store, async () => snapshot, write, snapshot, {
    automatic: true,
  });
  try {
    act(() => view.result.current.update("body", "Waiting text"));
    await act(async () => vi.advanceTimersByTimeAsync(2500));
    expect(write).not.toHaveBeenCalled();
    await act(async () => {
      modal.remove();
    });
    await act(async () => vi.advanceTimersByTimeAsync(2500));
    expect(write).toHaveBeenCalledTimes(1);
  } finally {
    view.unmount();
    modal.remove();
    vi.useRealTimers();
  }
});

it("automatically retries a confirmed database refusal after a pause", async () => {
  await initializeI18n("zh-CN");
  vi.useFakeTimers();
  const store = new DraftStore("current", backingStorage()().storage);
  const saved = { body: "Sample revised text", revision: 2 };
  const load = vi.fn(async () => snapshot);
  const write = vi
    .fn()
    .mockRejectedValueOnce(new ApiError(503, "database_busy", "Busy"))
    .mockResolvedValueOnce(saved);
  const view = editor(store, load, write, snapshot, { automatic: true });
  try {
    act(() => view.result.current.update("body", saved.body));
    await act(async () => vi.advanceTimersByTimeAsync(2500));
    expect(write).toHaveBeenCalledTimes(1);
    expect(own(store)?.retryRequired).toBe(false);
    expect(view.result.current.status).toMatchObject({
      state: "failed",
      reason: "墨台正忙，稍后会自动再存。",
    });
    await act(async () => vi.advanceTimersByTimeAsync(1000));
    expect(write).toHaveBeenCalledTimes(1);
    await act(async () => vi.advanceTimersByTimeAsync(2000));
    expect(write).toHaveBeenCalledTimes(2);
    expect(load).not.toHaveBeenCalled();
    expect(own(store)).toBeUndefined();
  } finally {
    view.unmount();
    vi.useRealTimers();
  }
});

it("waits for a structural revision change before flushing the edited record", async () => {
  await initializeI18n("en");
  const store = new DraftStore("current", backingStorage()().storage);
  const move = deferred<RecordValue>();
  const saved = { body: "Edited during move", revision: 3 };
  const write = vi.fn(async (draft: Draft<Fields>) => {
    expect(draft.revision).toBe(2);
    expect(draft.fields.body).toBe(saved.body);
    return saved;
  });
  const view = editor(store, async () => snapshot, write);
  await act(async () => {
    const moving = store.changeRevision(scope, 1, () => move.promise);
    view.result.current.update("body", saved.body);
    const saving = view.result.current.flushDraft();
    expect(write).not.toHaveBeenCalled();
    move.resolve({ ...snapshot, revision: 2 });
    await moving;
    expect(await saving).toEqual({ status: "confirmed", record: saved });
  });
  expect(write).toHaveBeenCalledTimes(1);
  view.unmount();
});

it("hides only exact saved text from recovery while retaining the stored draft", async () => {
  await initializeI18n("en");
  const storage = backingStorage()().storage;
  const origin = new DraftStore("origin", storage);
  const same = origin.write(scope, 1, "Node", { body: snapshot.body }).draft;
  const extra = new DraftStore("another", storage).write(scope, 1, "Node", {
    body: snapshot.body + " ",
  }).draft;
  const current = new DraftStore("current", storage);
  const view = editor(current, async () => snapshot, vi.fn());
  expect(
    view.result.current.recovery.candidates.map(({ version }) => version),
  ).toEqual([extra.version]);
  expect(origin.has(same)).toBe(true);
  view.unmount();
});

it("keeps live or changed source drafts and removes an unchanged closed source after confirmation", async () => {
  await initializeI18n("en");
  const storage = backingStorage()().storage;
  const live = new Set(["first", "current"]);
  const withClosedOwner = async <T,>(tabId: string, action: () => T) =>
    live.has(tabId) ? undefined : action();
  const first = new DraftStore("first", storage, undefined, withClosedOwner);
  const current = new DraftStore(
    "current",
    storage,
    undefined,
    withClosedOwner,
  );
  const load = async () => snapshot;
  const write = async ({ fields: changes }: Draft<Fields>) => ({
    ...snapshot,
    ...changes,
    revision: 2,
  });
  const view = editor(current, load, write);
  const source = first.write(scope, 1, "Sample", {
    body: "First version",
  }).draft;
  expect(await current.owner(source)).toBe("open");
  expect(await current.discardClosed(scope, source)).toBe(false);
  act(() => view.result.current.recovery.openDraft(source));
  await act(async () => expect(await view.result.current.save()).toBe(true));
  expect(first.has(source)).toBe(true);
  act(() => view.result.current.recovery.openDraft(source));
  const newer = first.write(scope, 1, "Sample", { body: "New text" }).draft;
  live.delete("first");
  expect(await current.owner(newer)).toBe("closed");
  await act(async () => expect(await view.result.current.save()).toBe(true));
  expect(first.has(newer)).toBe(true);
  act(() => view.result.current.recovery.openDraft(newer));
  await act(async () => expect(await view.result.current.save()).toBe(true));
  expect(first.has(newer)).toBe(false);
  const discard = first.write(scope, 2, "Sample", {
    body: "Explicit discard",
  }).draft;
  await act(async () =>
    expect(await view.result.current.recovery.discardSource(discard)).toBe(
      true,
    ),
  );
  expect(first.has(discard)).toBe(false);
  view.unmount();
});
