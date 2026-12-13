// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { Api } from "../src/api/client";
import { ApiError } from "../src/api/errors";
import { initializeI18n } from "../src/locales/i18n";
import { DraftStore, registerDraftWriter } from "../src/shared/draft-store";
import type { Draft } from "../src/shared/draft-store";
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
) {
  return renderHook(() =>
    useDraftedRecord({
      store,
      scope,
      record,
      fields,
      revision,
      load,
      write,
      automatic: false,
      title: () => "Sample",
      merge: (previous, changes, confirmed) => ({
        ...previous,
        ...changes,
        revision: confirmed ?? previous.revision,
      }),
    }),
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
            slot.hook.openDraft(incoming as Draft<Fields>);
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
  const view = editor(store, async () => record, write, record);
  act(() => view.result.current.stage({}));
  expect(view.result.current.draft?.fields).toEqual({});
  act(() => expect(view.result.current.requestCancel()).toBe(false));
  expect(view.result.current.confirmCancel).toBe(true);
  await store.flush(scope.accountId, unusedApi);
  expect(flushWrite).not.toHaveBeenCalled();
  view.unmount();
  expect(write).not.toHaveBeenCalled();
  const reopened = editor(store, async () => record, write, record);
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
  const view = editor(store, async () => record, write, record);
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
  expect(view.result.current.conflict).toEqual(current);
  await act(async () =>
    expect(await view.result.current.save(true, current, archive)).toBe(true),
  );
  expect(archive).toHaveBeenCalledTimes(1);
  expect(view.result.current.values.body).toBe(current.body);
  expect(own(store)).toBeUndefined();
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
  act(() => view.result.current.openDraft(source));
  await act(async () => expect(await view.result.current.save()).toBe(true));
  expect(first.has(source)).toBe(true);
  act(() => view.result.current.openDraft(source));
  const newer = first.write(scope, 1, "Sample", { body: "New text" }).draft;
  live.delete("first");
  expect(await current.owner(newer)).toBe("closed");
  await act(async () => expect(await view.result.current.save()).toBe(true));
  expect(first.has(newer)).toBe(true);
  act(() => view.result.current.openDraft(newer));
  await act(async () => expect(await view.result.current.save()).toBe(true));
  expect(first.has(newer)).toBe(false);
  const discard = first.write(scope, 2, "Sample", {
    body: "Explicit discard",
  }).draft;
  await act(async () =>
    expect(await view.result.current.discardSource(discard)).toBe(true),
  );
  expect(first.has(discard)).toBe(false);
  view.unmount();
});
