// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { I18nextProvider } from "react-i18next";
import { expect, it, vi } from "vitest";
import type { Api } from "../src/api/client";
import { ApiError } from "../src/api/errors";
import { initializeI18n } from "../src/locales/i18n";
import { ConflictDialog } from "../src/shared/ConflictDialog";
import {
  DraftStore,
  getDraftStore,
  registerDraftWriter,
} from "../src/shared/draft-store";
import {
  mockSignedIn,
  renderWithProviders,
  server,
  url,
  useTestServer,
  account,
} from "./support";

const scope = {
  accountId: account.id,
  projectId: "test-project",
  resource: "test-resource",
  resourceId: "test-node",
};
useTestServer();

it("keeps drafts from separate tabs and accounts isolated after reopening", () => {
  const first = new DraftStore("first", localStorage);
  const second = new DraftStore("second", localStorage);
  first.write(scope, 1, "Sample", { body: "First draft" });
  second.write(scope, 1, "Sample", { body: "Second draft" });
  const reopened = new DraftStore("first", localStorage);
  expect(
    reopened.list(scope.accountId, scope).map((draft) => draft.fields.body),
  ).toEqual(["First draft", "Second draft"]);
  expect(reopened.list("someone-else", scope)).toEqual([]);
});

it("rebases only this tab's draft based on the confirmed structural write", async () => {
  const first = new DraftStore("first", localStorage);
  const second = new DraftStore("second", localStorage);
  let confirm!: (value: { revision: number }) => void;
  const moved = first.changeRevision(
    scope,
    4,
    () =>
      new Promise<{ revision: number }>((resolve) => {
        confirm = resolve;
      }),
  );
  const own = first.write(scope, 4, "Sample", { body: "Local text" }).draft;
  const other = second.write(scope, 4, "Sample", { body: "Other text" }).draft;
  await Promise.resolve();
  confirm({ revision: 5 });
  await moved;
  expect(first.list(scope.accountId, scope)).toEqual([
    { ...own, revision: 5 },
    other,
  ]);

  await first.changeRevision(scope, 6, async () => ({ revision: 7 }));
  expect(first.list(scope.accountId, scope)[0]).toEqual({
    ...own,
    revision: 5,
  });
});

it("waits for the editor's post-move save before reporting drafts at sign-out", async () => {
  const movingScope = { ...scope, resource: "moving-outline" };
  const store = new DraftStore("first", localStorage);
  const writer = vi.fn(async () => 6);
  registerDraftWriter(movingScope.resource, writer);
  let finishMove!: (node: { revision: number }) => void;
  const move = new Promise<{ revision: number }>((resolve) => {
    finishMove = resolve;
  });
  let finishSave!: (revision: number) => void;
  const saving = new Promise<number>((resolve) => {
    finishSave = resolve;
  });
  const moving = store.changeRevision(movingScope, 4, () => move);
  store.write(movingScope, 4, "Sample", { body: "Text typed during the move" });
  const editorSave = store.pendingRevisionChange(movingScope)!.then(() => {
    const draft = store.list(movingScope.accountId, movingScope)[0]!;
    expect(draft.revision).toBe(5);
    return store.save(draft, () => saving);
  });
  const signOut = store.flush(scope.accountId, {} as Api);
  finishMove({ revision: 5 });
  await moving;
  const early = await Promise.race([
    signOut,
    new Promise<"waiting">((resolve) =>
      setTimeout(() => resolve("waiting"), 0),
    ),
  ]);
  expect(early).toBe("waiting");
  finishSave(6);
  await editorSave;
  expect(await signOut).toEqual([]);
  expect(store.isUnsafe()).toBe(false);
  expect(writer).not.toHaveBeenCalled();
});

it("keeps blocked drafts in memory and retains edits made during a save", async () => {
  const volatile = new DraftStore("first");
  const { draft: blocked, stored } = volatile.write(scope, 1, "Sample", {
    title: "Blocked text",
  });
  expect(stored).toBe(false);
  expect(volatile.isUnsafe()).toBe(true);
  expect(volatile.list(scope.accountId)[0]).toEqual(blocked);

  const store = new DraftStore("first", localStorage);
  const { draft } = store.write(scope, 1, "Sample", { title: "Before" });
  let finish: () => void = () => {};
  const request = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const saved = store.save(draft, () => request);
  let settled = false;
  const idle = store.waitForSave(scope).then(() => {
    settled = true;
  });
  expect(store.isUnsafe()).toBe(true);
  const { draft: newer } = store.write(scope, 1, "Sample", { title: "After" });
  await expect(store.save(newer, async () => {})).rejects.toThrow(
    "A different version of this draft is being saved",
  );
  expect(settled).toBe(false);
  finish();
  await Promise.all([saved, idle]);
  expect(settled).toBe(true);
  expect(store.list(scope.accountId)).toEqual([
    { ...newer, retryRequired: false },
  ]);
  expect(store.discard(draft)).toBe(false);
  expect(store.discard(newer)).toBe(true);
});

it("keeps a failed save and removes only a confirmed snapshot", async () => {
  const store = new DraftStore("first", localStorage);
  const { draft } = store.write(scope, 1, "Sample", { title: "Keep me" });
  await expect(
    store.save(draft, async () => {
      throw new Error("Failed write");
    }),
  ).rejects.toThrow("Failed write");
  expect(store.list(scope.accountId)).toEqual([
    { ...draft, retryRequired: true, failed: true },
  ]);
  await store.save(draft, async () => {});
  expect(store.list(scope.accountId)).toEqual([]);
});

it.each([
  new ApiError(422, "validation_failed", "Invalid"),
  new ApiError(409, "revision_conflict", "Conflict"),
])("clears the explicit retry flag on a confirmed refusal", async (failure) => {
  const store = new DraftStore("first", localStorage);
  const { draft } = store.write(scope, 1, "Sample", { body: "A draft" });
  await expect(
    store.save(draft, async () => {
      throw failure;
    }),
  ).rejects.toBe(failure);
  expect(
    new DraftStore("first", localStorage).list(scope.accountId)[0]
      ?.retryRequired,
  ).toBe(false);
  const read = vi.spyOn(Storage.prototype, "getItem");
  store.write(scope, 1, "Sample", { body: "A newer draft" });
  expect(read).not.toHaveBeenCalled();
  read.mockRestore();
});

it("keeps the conflict open if keeping the current version fails after copying", async () => {
  const user = userEvent.setup();
  vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
  const language = await initializeI18n("en");
  const onClose = vi.fn();
  render(
    <I18nextProvider i18n={language}>
      <ConflictDialog
        fields={[
          { label: "Body", mine: "Sample draft", current: "Current text" },
        ]}
        keepMine={async () => {}}
        keepCurrent={async () => {
          throw new ApiError(
            500,
            "discard_failed",
            "Draft could not be removed.",
          );
        }}
        onClose={onClose}
      />
    </I18nextProvider>,
  );
  await user.click(
    screen.getByRole("button", {
      name: "Copy my draft and keep the current version",
    }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Draft could not be removed.",
  );
  expect(screen.getByText("Sample draft")).toBeVisible();
  expect(onClose).not.toHaveBeenCalled();
  vi.restoreAllMocks();
});

it("vetoes reload on storage failure and asks before signing out without dropping the draft", async () => {
  mockSignedIn();
  server.use(
    http.delete(
      url("/api/local/session"),
      () => new HttpResponse(null, { status: 204 }),
    ),
  );
  const store = await getDraftStore();
  const original = Storage.prototype.setItem;
  const setter = vi
    .spyOn(Storage.prototype, "setItem")
    .mockImplementation(function (this: Storage, key, value) {
      if (key.startsWith("inkstage:draft:v1:"))
        throw new DOMException("Quota full", "QuotaExceededError");
      return original.call(this, key, value);
    });
  const { draft } = store.write(scope, 1, "Unfinished sample", {
    body: "Retain this",
  });
  setter.mockRestore();
  expect(
    window.dispatchEvent(
      new Event("inkstage:before-asset-reload", { cancelable: true }),
    ),
  ).toBe(false);
  await renderWithProviders();
  await userEvent.click(
    await screen.findByRole("button", { name: "Close session" }),
  );
  const dialog = await screen.findByRole("dialog", {
    name: "Some drafts are still unsaved",
  });
  expect(dialog).toHaveTextContent("Unfinished sample");
  await userEvent.click(
    screen.getByRole("button", { name: "Keep drafts and close session" }),
  );
  expect(
    await screen.findByRole("heading", {
      name: "Open Inkstage from its shortcut",
    }),
  ).toBeVisible();
  expect(store.list(account.id)).toContainEqual(draft);
  store.discard(draft);
});

it.each([
  ["Keep my draft", true, false],
  ["Discard my draft and keep the current version", false, true],
  ["Copy my draft and keep the current version", false, true],
])(
  "leaves the resolution to the author when they choose %s",
  async (action, mine, theirs) => {
    const user = userEvent.setup();
    const clipboard = vi
      .spyOn(navigator.clipboard, "writeText")
      .mockResolvedValue();
    const language = await initializeI18n("en");
    const keepMine = vi.fn(async () => {});
    const keepCurrent = vi.fn();
    const onClose = vi.fn();
    render(
      <I18nextProvider i18n={language}>
        <ConflictDialog
          fields={[
            { label: "Body", mine: "My sample", current: "Another sample" },
          ]}
          keepMine={keepMine}
          keepCurrent={keepCurrent}
          onClose={onClose}
        />
      </I18nextProvider>,
    );
    expect(screen.getByText("My sample")).toBeVisible();
    expect(screen.getByText("Another sample")).toBeVisible();
    expect(keepMine).not.toHaveBeenCalled();
    expect(keepCurrent).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: action }));
    expect(keepMine).toHaveBeenCalledTimes(mine ? 1 : 0);
    expect(keepCurrent).toHaveBeenCalledTimes(theirs ? 1 : 0);
    if (action.startsWith("Copy"))
      expect(clipboard).toHaveBeenCalledWith("Body\nMy sample");
    expect(onClose).toHaveBeenCalledOnce();
    clipboard.mockRestore();
  },
);
