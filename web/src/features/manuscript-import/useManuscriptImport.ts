import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import {
  confirmManuscript,
  changeEntries,
  changeHeadings,
  entryChoices,
  headingChoices,
  headingLocation,
  originalEntry,
  listManuscriptImports,
  previewManuscript,
  removeManuscript,
  sessionError,
} from "./api";
import type {
  Entry,
  EntryChoice,
  HeadingCandidate,
  Preview,
  Receipt,
  Removal,
  Selection,
} from "./api";

import {
  clearRemovedImport,
  ImportFileChanged,
  readImportFile,
  importOptionsKey,
  keepImportOptions,
  readImportOptions,
  readPendingImport,
  storePendingImport,
} from "./tab-options";

import { importKeys } from "./keys";

type Checked = {
  selection: Selection;
  preview: Preview;
  attempt: number;
  reportPending?: boolean;
};
type Replacement = {
  selection: Selection;
  entries: readonly Entry[];
  candidates: readonly HeadingCandidate[];
};

function originalEntries({ preview }: Checked) {
  const edits = new Map(
    preview.choices.entries?.map((item) => [item.id, item]),
  );
  return preview.entries.map((entry) =>
    originalEntry(entry, edits.get(entry.id), preview.report.findings),
  );
}

type EntrySnapshot = Pick<Replacement, "selection" | "entries">;
type UnmatchedChoice = { entry: Entry; choice: EntryChoice };

function matchingEntries(
  old: EntrySnapshot,
  fresh: readonly Entry[],
  sameFile = false,
) {
  const identity = (entry: Entry) =>
    JSON.stringify([
      entry.kind,
      entry.heading,
      entry.volume_heading,
      sameFile
        ? headingLocation(entry.place)
        : entry.heading || entry.volume_heading
          ? null
          : entry.first_line,
    ]);
  function unique(entries: readonly Entry[]) {
    const matches = new Map<string, number | undefined>();
    for (const entry of entries) {
      const key = identity(entry);
      matches.set(key, matches.has(key) ? undefined : entry.id);
    }
    return matches;
  }
  const before = unique(old.entries);
  const after = unique(fresh);
  const choices = new Map(
    entryChoices(old.selection).map((choice) => [choice.id, choice]),
  );
  const matches = new Map<number, number>();
  const restored = new Map<number, EntryChoice>();
  const unmatched: UnmatchedChoice[] = [];
  for (const entry of old.entries) {
    const key = identity(entry);
    const nextId = before.get(key) === entry.id ? after.get(key) : undefined;
    const choice = choices.get(entry.id);
    if (nextId !== undefined) matches.set(entry.id, nextId);
    if (!choice) continue;
    if (nextId === undefined) unmatched.push({ entry, choice });
    else restored.set(nextId, { ...choice, id: nextId });
  }
  function precedingScenes(
    entries: readonly Entry[],
    edits: ReadonlyMap<number, EntryChoice>,
  ) {
    let preceding: number | undefined;
    return new Map(
      entries.map(({ id }) => {
        const previous = preceding;
        const edit = edits.get(id);
        if (!edit?.merge && (!edit?.placement || edit.placement === "scene"))
          preceding = id;
        return [id, previous];
      }),
    );
  }
  const beforeScenes = precedingScenes(old.entries, choices);
  const sources = new Map(
    old.entries.flatMap((entry) => {
      const id = matches.get(entry.id);
      return id === undefined ? [] : [[id, entry] as const];
    }),
  );
  let preceding: number | undefined;
  for (const { id } of fresh) {
    const choice = restored.get(id);
    const source = sources.get(id);
    if (choice?.merge && source) {
      const previous = beforeScenes.get(source.id);
      if (
        preceding !== undefined &&
        (!sameFile ||
          (previous !== undefined && matches.get(previous) === preceding))
      )
        continue;
      restored.set(id, { ...choice, merge: false });
      unmatched.push({
        entry: source,
        choice: { id: source.id, merge: true, placement: "scene" },
      });
    }
    if (!choice?.placement || choice.placement === "scene") preceding = id;
  }
  return {
    restored: [...restored.values()].sort((a, b) => a.id - b.id),
    unmatched,
  };
}

export function useManuscriptImport(
  projectId: string,
  refreshScenes: () => Promise<void>,
) {
  const api = useApi();
  const { id: accountId } = useSignedInUser();
  const cache = useQueryClient();
  const history = useQuery({
    queryKey: importKeys.history(projectId),
    queryFn: ({ signal }) => listManuscriptImports(api, projectId, signal),
  });
  function refresh() {
    void refreshScenes();
    void cache.invalidateQueries({ queryKey: importKeys.history(projectId) });
  }
  const [selection, setSelection] = useState<Selection>();
  const [checked, setChecked] = useState<Checked>();
  const [headingDraft, setHeadingDraft] = useState<Selection["headingDraft"]>();
  const deferred = useRef<Selection>(undefined);
  const lastChecked = useRef<Checked>(undefined);
  const replacement = useRef<Replacement>(undefined);
  const replacementFile = useRef<File>(undefined);
  const reclassification = useRef<{ next: Selection; from: EntrySnapshot }>(
    undefined,
  );
  const [unmatchedChoices, setUnmatchedChoices] = useState<UnmatchedChoice[]>(
    [],
  );
  const [fileChanged, setFileChanged] = useState(false);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  const [writeError, setWriteError] = useState<ApiError>();
  const [receipt, setReceipt] = useState<Receipt>();
  const [removal, setRemoval] = useState<Removal & { importId: string }>();
  const pendingWrites = useRef(new Map<string, string>());
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState<"confirm" | "remove">();
  const activeWrite = useRef(false);
  const files = useRef(new WeakMap<File, string>());
  const fileDigests = useRef(new WeakMap<File, string>());
  const awaitingHash = useRef(new WeakSet<File>());
  const [optionsStored, setOptionsStored] = useState(true);
  const enabled = attempt > 0 && !receipt && !uncertain;
  const chapterPreview =
    checked?.selection === selection && checked?.attempt === attempt
      ? checked
      : undefined;
  const current = chapterPreview?.reportPending ? undefined : chapterPreview;

  const pendingKey =
    current &&
    importOptionsKey(accountId, projectId, current.preview.file_hash);
  const pendingId = pendingKey
    ? (pendingWrites.current.get(pendingKey) ?? readPendingImport(pendingKey))
    : undefined;
  const pendingMatches =
    pendingId !== undefined && pendingId === current?.preview.import_id;
  const differentPending = Boolean(pendingId) && !pendingMatches;
  const pendingAlreadySaved =
    differentPending &&
    Boolean(
      history.data?.some(
        ({ import_id, removed }) => import_id === pendingId && !removed,
      ),
    );

  const rejectChangedFile = useCallback((failed: Selection) => {
    const before = lastChecked.current;
    const original =
      reclassification.current?.next === failed
        ? reclassification.current.from
        : undefined;
    reclassification.current = undefined;
    deferred.current = undefined;
    setHeadingDraft(undefined);
    replacement.current = {
      selection: original?.selection ?? failed,
      candidates:
        before?.selection.file === failed.file &&
        before.selection.encoding === failed.encoding
          ? before.preview.heading_candidates
          : [],
      entries:
        original?.entries ??
        (before?.selection.file === failed.file &&
        before.selection.encoding === failed.encoding &&
        before.selection.rules === failed.rules
          ? originalEntries(before)
          : []),
    };
    replacementFile.current = undefined;
    setSelection(undefined);
    setChecked(undefined);
    lastChecked.current = undefined;
    setAttempt(0);
    setCheckError(undefined);
    setWriteError(undefined);
    setChecking(false);
    setUncertain(undefined);
    setFileChanged(true);
  }, []);

  useEffect(() => {
    if (!selection || !enabled || deferred.current === selection) return;
    const controller = new AbortController();
    setChecking(true);
    setCheckError(undefined);
    const timer = setTimeout(async () => {
      try {
        const upload = await readImportFile(
          selection.file,
          fileDigests.current.get(selection.file),
        );
        if (controller.signal.aborted) return;
        if (upload.hash) fileDigests.current.set(selection.file, upload.hash);
        if (!files.current.has(selection.file)) {
          const { hash } = upload;
          if (hash) {
            files.current.set(selection.file, hash);
            const key = importOptionsKey(accountId, projectId, hash);
            const saved = readImportOptions(key);
            if (saved) {
              replacement.current = undefined;
              replacementFile.current = undefined;
              setHeadingDraft(saved.headingDraft);
              setSelection({
                ...saved,
                headingDraft: undefined,
                file: selection.file,
              });
              return;
            }
          }
        }
        const preview = await previewManuscript(
          api,
          projectId,
          { ...selection, file: upload.file },
          controller.signal,
        );
        if (controller.signal.aborted) return;
        if (files.current.get(selection.file) !== preview.file_hash) {
          const key = importOptionsKey(accountId, projectId, preview.file_hash);
          files.current.set(selection.file, preview.file_hash);
          const hadEdit = awaitingHash.current.delete(selection.file);
          if (hadEdit) setOptionsStored(keepImportOptions(key, selection));
          const saved = hadEdit ? undefined : readImportOptions(key);
          if (saved) {
            replacement.current = undefined;
            replacementFile.current = undefined;
            setHeadingDraft(saved.headingDraft);
            const restored = {
              ...saved,
              headingDraft: undefined,
              file: selection.file,
            };
            setSelection(restored);
            return;
          }
        }
        if (selection.file === replacementFile.current && replacement.current) {
          if (!headingChoices(selection).length) {
            const old = new Map(
              replacement.current.candidates.map((item) => [
                headingLocation(item.place),
                item.text,
              ]),
            );
            const fresh = new Map(
              preview.heading_candidates.map((item) => [
                headingLocation(item.place),
                item.text,
              ]),
            );
            const carried = headingChoices(
              replacement.current.selection,
            ).filter((item) => {
              const key = headingLocation(item);
              return old.has(key) && old.get(key) === fresh.get(key);
            });
            if (carried.length) {
              const next = changeHeadings(selection, carried);
              const key = importOptionsKey(
                accountId,
                projectId,
                preview.file_hash,
              );
              setOptionsStored(keepImportOptions(key, next));
              setSelection(next);
              return;
            }
          }
          const { restored } = matchingEntries(
            replacement.current,
            preview.entries,
          );
          replacement.current = undefined;
          replacementFile.current = undefined;
          if (restored.length) {
            const next = changeEntries(selection, restored);
            const key = importOptionsKey(
              accountId,
              projectId,
              preview.file_hash,
            );
            setOptionsStored(keepImportOptions(key, next));
            setSelection(next);
            return;
          }
        }
        if (reclassification.current?.next === selection) {
          const { restored, unmatched } = matchingEntries(
            reclassification.current.from,
            preview.entries,
            true,
          );
          reclassification.current = undefined;
          setUnmatchedChoices(unmatched);
          const next = changeEntries(selection, restored);
          const key = importOptionsKey(accountId, projectId, preview.file_hash);
          setOptionsStored(keepImportOptions(key, next));
          setHeadingDraft(undefined);
          if (restored.length) {
            // The chapter view only needs the new boundaries. Build the signed
            // report with the remapped choices when the author opens it.
            deferred.current = next;
            const unsent = {
              selection: next,
              preview,
              attempt,
              reportPending: true,
            };
            setChecked(unsent);
            lastChecked.current = unsent;
            setSelection(next);
            return;
          }
        }
        const verified = { selection, preview, attempt };
        lastChecked.current = verified;
        setChecked(verified);
      } catch (error) {
        if (!controller.signal.aborted && error instanceof ImportFileChanged)
          rejectChangedFile(selection);
        if (
          !controller.signal.aborted &&
          !sessionError(error) &&
          error instanceof ApiError
        )
          setCheckError(error);
      } finally {
        if (!controller.signal.aborted) setChecking(false);
      }
    }, 350);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [
    api,
    accountId,
    projectId,
    selection,
    attempt,
    enabled,
    rejectChangedFile,
  ]);

  useEffect(() => {
    if (!selection && !busy) return;
    function protect(event: Event) {
      event.preventDefault();
    }
    window.addEventListener("inkstage:before-asset-reload", protect);
    if (!receipt || busy || uncertain)
      window.addEventListener("beforeunload", protect);
    return () => {
      window.removeEventListener("inkstage:before-asset-reload", protect);
      window.removeEventListener("beforeunload", protect);
    };
  }, [selection, busy, receipt, uncertain]);

  const retryPreview = useCallback(() => {
    deferred.current = undefined;
    setAttempt((value) => value + 1);
  }, []);

  function choose(next: Selection | undefined, changedFile = false) {
    if (activeWrite.current || uncertain === "remove") return;
    setUncertain(undefined);
    if (changedFile) {
      reclassification.current = undefined;
      deferred.current = undefined;
      setHeadingDraft(undefined);
      setUnmatchedChoices([]);
      const before = replacement.current?.selection;
      if (next && before && next.file.name === before.file.name) {
        replacementFile.current = next.file;
        next = {
          ...before,
          file: next.file,
          entriesBySplit: {},
          headingsByEncoding: {},
        };
      } else {
        replacement.current = undefined;
        replacementFile.current = undefined;
      }
      setFileChanged(false);
    }
    const sameSplit =
      next &&
      selection &&
      next.file === selection.file &&
      next.rules === selection.rules &&
      next.encoding === selection.encoding &&
      next.headingsByEncoding === selection.headingsByEncoding;
    const pendingHeadings = sameSplit ? headingDraft : undefined;
    if (!sameSplit) setHeadingDraft(undefined);
    if (next) {
      const fileHash = files.current.get(next.file);
      if (fileHash) {
        setOptionsStored(
          keepImportOptions(importOptionsKey(accountId, projectId, fileHash), {
            ...next,
            headingDraft: pendingHeadings,
          }),
        );
      } else if (!changedFile) {
        awaitingHash.current.add(next.file);
        setOptionsStored(false);
      } else {
        setOptionsStored(!awaitingHash.current.has(next.file));
      }
    }
    if (next && sameSplit && deferred.current === selection && checked) {
      deferred.current = next;
      const unsent = { ...checked, selection: next };
      lastChecked.current = unsent;
      setChecked(unsent);
    }
    setSelection(next);
    setCheckError(undefined);
    setWriteError(undefined);
    if (changedFile) {
      setRemoval(undefined);
      setAttempt(0);
      setChecked(undefined);
      setChecking(false);
    }
  }

  function stageHeadings(next: Selection) {
    if (!selection) return;
    const mode = next.rules.doubtful_headings ?? "auto";
    const headings = headingChoices(next);
    const changed =
      mode !== (selection.rules.doubtful_headings ?? "auto") ||
      JSON.stringify(headings) !== JSON.stringify(headingChoices(selection));
    const draft = changed ? { mode, headings } : undefined;
    setHeadingDraft(draft);
    const fileHash = files.current.get(selection.file);
    if (fileHash)
      setOptionsStored(
        keepImportOptions(importOptionsKey(accountId, projectId, fileHash), {
          ...selection,
          headingDraft: draft,
        }),
      );
  }

  function applyHeadings() {
    if (!headingDraft || !selection) return;
    const next = changeHeadings(
      {
        ...selection,
        rules: { ...selection.rules, doubtful_headings: headingDraft.mode },
      },
      headingDraft.headings,
    );
    if (!checked || !selection || activeWrite.current || uncertain === "remove")
      return;
    const unedited = changeEntries(next, []);
    reclassification.current = {
      next: unedited,
      from: { selection, entries: originalEntries(checked) },
    };
    // Keep the last verified options in the tab until the new entries have been matched.
    setSelection(unedited);
    setUncertain(undefined);
    setCheckError(undefined);
    setWriteError(undefined);
  }

  async function write<T>(
    kind: "confirm" | "remove",
    dispatch: () => Promise<T>,
    done: (value: T) => void | Promise<void>,
    rejected?: (error: ApiError) => void,
  ) {
    if (
      activeWrite.current ||
      (uncertain && (kind !== "confirm" || !pendingMatches))
    )
      return false;
    activeWrite.current = true;
    setBusy(true);
    setWriteError(undefined);
    try {
      const response = await dispatch();
      if (response === undefined) {
        setUncertain(kind);
        refresh();
        return false;
      }
      await done(response);
      setUncertain(undefined);
      refresh();
      return true;
    } catch (error) {
      if (sessionError(error)) return false;
      if (error instanceof ImportFileChanged) return false;
      if (
        !(error instanceof ApiError) ||
        error.status === 0 ||
        error.status >= 500 ||
        (error.status >= 200 && error.status < 300)
      ) {
        setUncertain(kind);
        refresh();
      }
      if (error instanceof ApiError) {
        setWriteError(error);
        if (error.status >= 400 && error.status < 500) rejected?.(error);
      }
      return false;
    } finally {
      activeWrite.current = false;
      setBusy(false);
    }
  }

  function clearPending(key: string) {
    pendingWrites.current.delete(key);
    storePendingImport(key);
  }

  function refreshReceipt(restoredId?: string) {
    if (restoredId) {
      setReceipt((previous) =>
        previous && !previous.remaining_scene_ids.includes(restoredId)
          ? {
              ...previous,
              remaining_scene_ids: [
                ...previous.remaining_scene_ids,
                restoredId,
              ],
            }
          : previous,
      );
    }
    refresh();
  }

  function confirm(reviewAgain: () => void) {
    if (
      !current ||
      !pendingKey ||
      pendingAlreadySaved ||
      receipt ||
      activeWrite.current ||
      uncertain === "remove"
    )
      return Promise.resolve(false);
    const { preview } = current;
    return write(
      "confirm",
      async () => {
        let upload: File;
        try {
          ({ file: upload } = await readImportFile(
            current.selection.file,
            fileDigests.current.get(current.selection.file),
          ));
        } catch (error) {
          if (error instanceof ImportFileChanged)
            rejectChangedFile(current.selection);
          throw error;
        }
        if (differentPending) {
          await cache.cancelQueries({
            queryKey: importKeys.history(projectId),
            exact: true,
          });
          const refreshed = await history.refetch();
          if (refreshed.isError) return null;
          if (
            refreshed.data?.some(
              ({ import_id, removed }) => import_id === pendingId && !removed,
            )
          )
            return null;
        }
        pendingWrites.current.set(pendingKey, preview.import_id);
        const savedChoices = keepImportOptions(pendingKey, current.selection);
        const savedConfirmation = storePendingImport(
          pendingKey,
          preview.import_id,
        );
        setOptionsStored(savedChoices && savedConfirmation);
        return confirmManuscript(
          api,
          projectId,
          { ...current.selection, file: upload },
          preview,
        );
      },
      async (result) => {
        if (result === null) return;
        clearPending(pendingKey);
        await refreshScenes();
        setReceipt(result);
      },
      (error) => {
        if (!pendingMatches) clearPending(pendingKey);
        if (
          ["import.preview_changed", "import.difference_unaccepted"].includes(
            error.code,
          )
        ) {
          setUncertain(undefined);
          retryPreview();
          reviewAgain();
        }
      },
    );
  }

  function remove(importId: string) {
    return write(
      "remove",
      () => removeManuscript(api, projectId, importId),
      (result) => {
        clearRemovedImport(accountId, projectId, importId);
        for (const [key, pendingId] of pendingWrites.current) {
          if (pendingId === importId) pendingWrites.current.delete(key);
        }
        setRemoval({ ...result, importId });
      },
    );
  }

  const reclassifying = reclassification.current;
  return {
    selection,
    fileChanged,
    reviewPending: () => setUncertain(undefined),
    choose,
    headingDraft,
    stageHeadings,
    applyHeadings,
    chapterReady: Boolean(chapterPreview),
    reportPending: Boolean(chapterPreview?.reportPending),
    unmatchedChoices,
    preview: checked?.preview,
    previewSelection: checked?.selection,
    previousChapterSelection:
      reclassifying && reclassifying.next === selection
        ? reclassifying.from.selection
        : checked &&
          selection && {
            ...checked.selection,
            entriesBySplit: selection.entriesBySplit,
          },
    current: current?.preview,
    checking,
    checkError,
    retryPreview,
    receipt,
    removal,
    busy,
    optionsStored,
    history,
    refreshReceipt,
    differentPending,
    pendingAlreadySaved,
    pendingMatches,
    uncertain,
    writeError,
    refresh,
    confirm,
    remove,
  };
}
