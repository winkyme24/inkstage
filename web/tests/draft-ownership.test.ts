// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { DraftStore, getDraftStore } from "../src/shared/draft-store";

const scope = {
  accountId: "sample-account",
  projectId: "sample-project",
  resource: "outline",
  resourceId: "sample-node",
};

afterEach(() => vi.unstubAllGlobals());

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return {
    get length() {
      return values.size;
    },
    key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => {
      values.set(key, value);
    },
    removeItem: (key) => {
      values.delete(key);
    },
    clear: () => values.clear(),
  };
}

it("checks closed ownership concurrently and retries confirmed cleanup after reopening", async () => {
  const storage = memoryStorage();
  vi.stubGlobal("localStorage", storage);
  vi.stubGlobal("sessionStorage", memoryStorage());
  const live = new Set(["inkstage:draft-tab:source"]);
  const shared = new Map<string, number>();
  vi.stubGlobal("navigator", {
    locks: {
      async request(
        name: string,
        options: LockOptions,
        callback: (lock: Lock | null) => unknown,
      ) {
        const mode = options.mode ?? "exclusive";
        if (live.has(name) || (mode === "exclusive" && shared.has(name)))
          return callback(null);
        if (mode === "exclusive") live.add(name);
        else shared.set(name, (shared.get(name) ?? 0) + 1);
        try {
          return await callback({ name, mode });
        } finally {
          if (mode === "exclusive") live.delete(name);
          else if (shared.get(name) === 1) shared.delete(name);
          else shared.set(name, shared.get(name)! - 1);
        }
      },
    },
  });
  const withClosedOwner = async <T>(id: string, action: () => T) =>
    live.has(`inkstage:draft-tab:${id}`) ? undefined : action();
  const source = new DraftStore("source", storage, undefined, withClosedOwner);
  const current = await getDraftStore();
  const original = source.write(scope, 1, "Node", {
    body: "Recoverable text",
  }).draft;
  const copy = current.write(
    scope,
    1,
    "Node",
    original.fields,
    false,
    original,
  ).draft;
  await current.save(copy, async () => 2);
  expect(await current.owner(original)).toBe("open");
  expect(source.has(original)).toBe(true);

  live.delete("inkstage:draft-tab:source");
  // Two observers must both see the closure, even if one is doing cleanup.
  expect(
    await Promise.all([current.owner(original), current.owner(original)]),
  ).toEqual(["closed", "closed"]);
  expect(source.has(original)).toBe(false);

  live.add("inkstage:draft-tab:source");
  const another = source.write(scope, 2, "Node", {
    body: "Saved before closing",
  }).draft;
  await current.save(
    current.write(scope, 2, "Node", another.fields, false, another).draft,
    async () => 3,
  );
  live.delete("inkstage:draft-tab:source");
  const reopened = new DraftStore(
    "reopened",
    storage,
    undefined,
    withClosedOwner,
  );
  expect(await reopened.owner(another)).toBe("closed");
  expect(reopened.list(scope.accountId, scope)).toEqual([]);
});
