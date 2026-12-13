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

function random(seed: number) {
  let state = seed;
  return (max: number) => {
    state = (Math.imul(state, 1_664_525) + 1_013_904_223) >>> 0;
    return (state >>> 8) % max;
  };
}

const refusedWrite = () =>
  new ApiError(422, "validation_error", "Refused draft");
const conflict = () => new ApiError(409, "revision_conflict", "Changed draft");
const lostAnswer = () => new ApiError(0, "network", "Answer unknown");
const unusedApi = {} as Api;

type Slot = ReturnType<typeof makeSlot>;
function makeSlot(
  id: string,
  local: ReturnType<ReturnType<typeof backingStorage>>,
) {
  return {
    id,
    local,
    store: new DraftStore(id, local.storage),
    body: undefined as string | undefined,
    signedIn: true,
    denied: false,
    pending: undefined as
      | undefined
      | {
          draft: Draft;
          resolve: (revision: number) => void;
          reject: (reason: Error) => void;
          finished: Promise<unknown>;
        },
  };
}

function own(slot: Slot) {
  return slot.store
    .list(scope.accountId, scope)
    .find(({ tabId }) => tabId === slot.id);
}

it("preserves the latest text in randomized multi-window histories", async () => {
  const covered = new Set<string>();
  for (let seed = 1; seed <= 100; seed++) {
    const choose = random(seed);
    const makeLocal = backingStorage();
    const slots = [
      makeSlot("first", makeLocal()),
      makeSlot("second", makeLocal()),
    ];
    const server = { body: "Server text", revision: 1 };
    registerDraftWriter(scope.resource, async (_, draft) => {
      if (draft.revision !== server.revision) throw conflict();
      server.body = String(draft.fields.body);
      return ++server.revision;
    });
    for (let step = 0; step < 100; step++) {
      const slot = slots[choose(slots.length)]!;
      const snapshot = own(slot);
      switch (choose(10)) {
        case 0:
        case 1:
          if (slot.signedIn) {
            covered.add("typing");
            slot.body = (slot.body ?? "") + ` Passage ${seed}-${step}.`;
            slot.store.write(
              scope,
              snapshot?.revision ?? server.revision,
              "Sample",
              { body: slot.body },
            );
          }
          break;
        case 2:
          if (snapshot && !slot.pending && slot.signedIn) {
            covered.add("slow save");
            let resolve: (revision: number) => void = () => {};
            let reject: (error: Error) => void = () => {};
            const request = new Promise<number>((ok, fail) => {
              resolve = ok;
              reject = fail;
            });
            slot.pending = {
              draft: snapshot,
              resolve,
              reject,
              finished: slot.store
                .save(snapshot, () => request)
                .catch((error: unknown) => error),
            };
          }
          break;
        case 3:
          if (slot.pending) {
            const attempt = slot.pending;
            const outcome = choose(4);
            if (outcome < 2 && attempt.draft.revision === server.revision) {
              server.body = String(attempt.draft.fields.body);
              server.revision++;
              if (outcome === 0) {
                covered.add("confirmed");
                if (slot.body === server.body) slot.body = undefined;
                attempt.resolve(server.revision);
              } else {
                covered.add("unknown after commit");
                attempt.reject(lostAnswer());
              }
            } else {
              covered.add("failed save");
              attempt.reject(outcome === 3 ? lostAnswer() : refusedWrite());
            }
            await attempt.finished;
            slot.pending = undefined;
          }
          break;
        case 4:
          if (!slot.pending && snapshot && slot.signedIn) {
            covered.add("discard");
            expect(slot.store.discard(snapshot)).toBe(true);
            slot.body = undefined;
          }
          break;
        case 5:
          if (!slot.store.isUnsafe()) {
            covered.add("reload");
            slot.store = new DraftStore(slot.id, slot.local.storage);
          } else covered.add("reload veto");
          break;
        case 6:
          if (slots.length < 4) {
            covered.add("duplicate");
            slots.push(makeSlot(`duplicate-${slots.length}`, makeLocal()));
          } else if (!snapshot && !slot.pending && slot.signedIn) {
            const source = slots.find((entry) => entry !== slot && own(entry));
            const incoming = source && own(source);
            if (incoming) {
              covered.add("copy");
              expect(slot.store.discard(incoming)).toBe(false);
              slot.body = String(incoming.fields.body);
              slot.store.write(scope, incoming.revision, incoming.title, {
                body: slot.body,
              });
            }
          }
          break;
        case 7:
          slot.denied = !slot.denied;
          slot.local.refuse(slot.denied);
          if (slot.denied) covered.add("storage refused");
          break;
        case 8:
          if (!slot.pending && slot.signedIn) {
            covered.add("sign-out");
            const willSave =
              snapshot &&
              !snapshot.retryRequired &&
              !snapshot.failed &&
              snapshot.revision === server.revision;
            await slot.store.flush(scope.accountId, unusedApi);
            if (willSave) slot.body = undefined;
            slot.signedIn = false;
          } else if (!slot.signedIn) {
            covered.add("return");
            slot.signedIn = true;
          }
          break;
        case 9:
          if (
            snapshot?.retryRequired &&
            snapshot.revision < server.revision &&
            snapshot.fields.body === server.body &&
            !slot.pending
          ) {
            covered.add("verify lost answer");
            expect(slot.store.acknowledge(snapshot, server.revision)).toBe(
              true,
            );
            slot.body = undefined;
          }
          break;
      }
      for (const entry of slots) {
        const actual = own(entry)?.fields.body;
        if (actual !== entry.body)
          expect(actual, `seed ${seed}, step ${step}, window ${entry.id}`).toBe(
            entry.body,
          );
        if (entry.store.list("another-account", scope).length)
          throw new Error(
            `Draft crossed an account at seed ${seed}, step ${step}`,
          );
      }
    }
    for (const { pending } of slots) {
      pending?.reject(lostAnswer());
      await pending?.finished;
    }
  }
  expect([...covered].sort()).toEqual(
    [
      "confirmed",
      "copy",
      "discard",
      "duplicate",
      "failed save",
      "reload",
      "reload veto",
      "return",
      "sign-out",
      "slow save",
      "storage refused",
      "typing",
      "unknown after commit",
      "verify lost answer",
    ].sort(),
  );
}, 30_000);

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
