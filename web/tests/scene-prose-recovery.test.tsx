// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { expect, it } from "vitest";
import { ApiError } from "../src/api/errors";
import { proseFields } from "../src/features/scenes/draft-data";
import type {
  ProseDraft,
  ProseFields,
} from "../src/features/scenes/draft-data";
import { initializeI18n } from "../src/locales/i18n";
import { DraftStore } from "../src/shared/draft-store";
import type { Draft } from "../src/shared/draft-store";
import { useDraftedRecord } from "../src/shared/useDraftedRecord";

const scope = {
  accountId: "sample-account",
  projectId: "sample-project",
  resource: "scene-prose",
  resourceId: "sample-scene",
};

function random(seed: number) {
  let next = seed;
  return (max: number) => {
    next = (Math.imul(next, 1664525) + 1013904223) >>> 0;
    return (next >>> 8) % max;
  };
}

it("preserves both texts across randomized two-window saves, refusals and reloads", async () => {
  await initializeI18n("en");
  const roll = random(67);
  const refusals = new Set<number>();
  for (let index = 0; index < 16; index += 1) {
    let confirmed: ProseDraft = {
      text: "",
      revision: 0,
      parent_ids: [],
      updated_at: null,
    };
    const archive = new Set<string>();
    const seededFault = roll(4);
    refusals.add(seededFault);
    let fault = seededFault;
    const values = new Map<string, string>();
    const storage: Storage = {
      get length() {
        return values.size;
      },
      clear: () => values.clear(),
      getItem: (key) => values.get(key) ?? null,
      key: (index) => Array.from(values.keys())[index] ?? null,
      removeItem: (key) => {
        values.delete(key);
      },
      setItem: (key, value) => {
        values.set(key, value);
      },
    };
    const write = async (snapshot: Draft<ProseFields>) => {
      if (snapshot.revision !== confirmed.revision)
        throw new ApiError(409, "revision_conflict", "The draft changed.");
      const failure = fault;
      fault = 0;
      if (failure === 1)
        throw new ApiError(422, "validation_failed", "The draft was refused.");
      if (failure === 2)
        throw new ApiError(
          401,
          "auth.authentication_required",
          "Sign in again.",
        );
      confirmed = {
        ...confirmed,
        text: snapshot.fields.text!,
        revision: confirmed.revision + 1,
      };
      if (failure === 3)
        throw new ApiError(0, "network", "The response was lost.");
      return confirmed;
    };
    const mount = (id: string) =>
      renderHook(() => {
        const [store] = useState(() => new DraftStore(id, storage));
        return useDraftedRecord({
          store,
          scope,
          record: confirmed,
          fields: proseFields,
          revision: (value) => value.revision,
          title: () => "Example scene",
          versioned: true,
          automatic: false,
          merge: (before, changes, revision) => ({
            ...before,
            ...changes,
            revision: revision ?? before.revision,
          }),
          load: async () => confirmed,
          write,
        });
      });
    const tabs = [mount("left"), mount("right")] as const;
    const entries = [
      "左边写下的第 " + index + " 段。",
      "右边写下的第 " + index + " 段。",
    ] as const;
    const first = roll(2) as 0 | 1;
    const second = first === 0 ? 1 : 0;
    await act(async () => {
      tabs[0].result.current.update("text", entries[0]);
      tabs[1].result.current.update("text", entries[1]);
    });
    await act(async () => {
      await tabs[first].result.current.flushDraft();
    });
    const firstId = first === 0 ? "left" : "right";
    tabs[first].unmount();
    const again = mount(firstId);
    expect(again.result.current.values.text).toBe(entries[first]);
    await act(async () => {
      await again.result.current.flushDraft();
    });
    expect(confirmed.text).toBe(entries[first]);

    await act(async () => {
      await tabs[second].result.current.flushDraft();
    });
    const other = tabs[second].result.current.conflict.current;
    expect(other).toMatchObject({
      text: entries[first],
      revision: confirmed.revision,
    });
    expect(tabs[second].result.current.values.text).toBe(entries[second]);
    const keepSecond = roll(2) === 0;
    await act(async () => {
      const resolved = await tabs[second].result.current.conflict.resolve(
        async (snapshot) => {
          if (keepSecond) {
            archive.add(confirmed.text);
            confirmed = {
              ...confirmed,
              text: snapshot.fields.text!,
              revision: confirmed.revision + 1,
            };
          } else {
            archive.add(snapshot.fields.text!);
          }
          return confirmed;
        },
      );
      expect(resolved).toBe(true);
    });
    expect(new Set([confirmed.text, ...archive])).toEqual(new Set(entries));
    again.unmount();
    tabs[second].unmount();
  }
  expect(refusals.size).toBe(4);
});
