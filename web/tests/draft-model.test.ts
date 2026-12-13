import { expect, it, vi } from "vitest";
import type { Api } from "../src/api/client";
import { ApiError } from "../src/api/errors";
import { DraftStore, registerDraftWriter } from "../src/shared/draft-store";
import type { Draft } from "../src/shared/draft-store";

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

const unusedApi = {} as Api;

it("notifies a reopened editor without replacing its newer draft during a slow save", async () => {
  const storage = backingStorage()().storage;
  const store = new DraftStore("owner", storage);
  const { draft: first } = store.write(scope, 1, "Sample", {
    title: "Saved title",
    body: "A.",
  });
  let finish: (value: number) => void = () => {};
  const working = store.save(
    first,
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await Promise.resolve();
  store.write(scope, 1, "Sample", { title: "Saved title", body: "A. B." });
  const newest = store.write(scope, 1, "Sample", {
    title: "Saved title",
    body: "A. B. C.",
  }).draft;
  const listener = vi.fn();
  store.subscribe(listener, scope);
  finish(2);
  await working;
  expect(listener).toHaveBeenCalledWith(
    expect.objectContaining({
      kind: "saved",
      draft: first,
      revision: 2,
      previousVersion: newest.version,
    }),
  );
  expect(new DraftStore("owner", storage).list(scope.accountId, scope)).toEqual(
    [
      expect.objectContaining({
        revision: 2,
        version: newest.version,
        fields: { body: "A. B. C." },
      }),
    ],
  );
});

it("a save in another window asks the original editor to verify the server before discarding its own text", async () => {
  const storage = backingStorage()().storage;
  const first = new DraftStore("first", storage);
  const owner = first.write(scope, 1, "Sample", { body: "One. Two." }).draft;
  const listener = vi.fn();
  first.subscribe(listener, scope);
  const second = new DraftStore("second", storage, (receipt) =>
    first.receiveReceipt(receipt),
  );
  const copy = second.write(scope, 1, "Sample", { body: "One." }).draft;
  expect(second.discard(owner)).toBe(false);
  await expect(second.save(owner, async () => 2)).rejects.toThrow("copy");
  await second.save(copy, async () => 2);
  expect(listener).toHaveBeenCalledWith({
    kind: "remote",
    draft: owner,
    revision: 2,
  });
  expect(first.list(scope.accountId)).toEqual([owner]);
});

it("reports a save from sign-out to a still-open editor and leaves a foreign draft alone", async () => {
  const storage = backingStorage()().storage;
  const store = new DraftStore("owner", storage);
  const foreign = new DraftStore("foreign", storage);
  const savedScope = { ...scope, resource: "flush-model" };
  const { draft } = store.write(savedScope, 1, "Sample", { body: "Own text" });
  const previous = foreign.write(savedScope, 1, "Sample", {
    body: "Other window",
  }).draft;
  const report = vi.fn();
  store.subscribe(report, savedScope);
  registerDraftWriter(savedScope.resource, async () => 2);
  expect(await store.flush(scope.accountId, unusedApi)).toEqual([]);
  expect(report).toHaveBeenCalledWith(
    expect.objectContaining({ kind: "saved", draft, revision: 2 }),
  );
  expect(foreign.list(scope.accountId)).toEqual([previous]);
});

it("keeps the exact draft visible when its explicit removal is refused", () => {
  const storage = backingStorage()().storage;
  const store = new DraftStore("owner", storage);
  const { draft } = store.write(scope, 1, "Sample", { body: "Still here" });
  storage.removeItem = () => {
    throw new Error("Storage refused");
  };
  expect(store.discard(draft)).toBe(false);
  expect(store.list(scope.accountId)).toEqual([draft]);
});
