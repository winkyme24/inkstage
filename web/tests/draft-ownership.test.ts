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

it("checks ownership concurrently without deleting a saved copy?s longer source during reload or closure", async () => {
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
  const longer = "The first paragraph.\n\nThe second paragraph.";
  const original = source.write(scope, 1, "Node", { body: longer }).draft;
  const copy = current.write(
    scope,
    1,
    "Node",
    { body: "The first paragraph." },
    false,
    original,
  ).draft;
  await current.save(copy, async () => 2);
  expect(await current.owner(original)).toBe("open");

  // The source's lock can be free between documents during a reload.
  live.delete("inkstage:draft-tab:source");
  expect(
    await Promise.all([current.owner(original), current.owner(original)]),
  ).toEqual(["closed", "closed"]);
  live.add("inkstage:draft-tab:source");
  const reloaded = new DraftStore(
    "source",
    storage,
    undefined,
    withClosedOwner,
  );
  expect(reloaded.list(scope.accountId, scope)[0]?.fields.body).toBe(longer);
  expect(await current.owner(original)).toBe("open");

  live.delete("inkstage:draft-tab:source");
  expect(await current.owner(original)).toBe("closed");
  expect(current.list(scope.accountId, scope)[0]?.fields.body).toBe(longer);
});
