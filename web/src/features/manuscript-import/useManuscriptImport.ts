import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import {
  confirmManuscript,
  listManuscriptImports,
  previewManuscript,
  removeManuscript,
  sessionError,
} from "./api";
import type { Preview, Receipt, Removal, Selection } from "./api";

import {
  clearRemovedImport,
  importFileHash,
  importOptionsKey,
  keepImportOptions,
  readImportOptions,
  readPendingImport,
  storePendingImport,
} from "./tab-options";

import { importKeys } from "./keys";

type Checked = { selection: Selection; preview: Preview; attempt: number };

export function useManuscriptImport(
  projectId: string,
  refreshScenes: () => void,
) {
  const api = useApi();
  const { id: accountId } = useSignedInUser();
  const cache = useQueryClient();
  const history = useQuery({
    queryKey: importKeys.history(projectId),
    queryFn: ({ signal }) => listManuscriptImports(api, projectId, signal),
  });
  function refresh() {
    refreshScenes();
    void cache.invalidateQueries({ queryKey: importKeys.history(projectId) });
  }
  const [selection, setSelection] = useState<Selection>();
  const [checked, setChecked] = useState<Checked>();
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
  const awaitingHash = useRef(new WeakSet<File>());
  const [optionsStored, setOptionsStored] = useState(true);
  const enabled = attempt > 0 && !receipt && !uncertain;
  const current =
    checked?.selection === selection && checked?.attempt === attempt
      ? checked
      : undefined;

  const pendingKey =
    current &&
    importOptionsKey(accountId, projectId, current.preview.file_hash);
  const pendingId = pendingKey
    ? (pendingWrites.current.get(pendingKey) ?? readPendingImport(pendingKey))
    : undefined;
  const pendingMatches =
    pendingId !== undefined && pendingId === current?.preview.import_id;
  const differentPending =
    Boolean(pendingId) &&
    !pendingMatches &&
    !history.data?.some(({ import_id }) => import_id === pendingId);

  useEffect(() => {
    if (!selection || !enabled) return;
    const controller = new AbortController();
    setChecking(true);
    setCheckError(undefined);
    const timer = setTimeout(async () => {
      try {
        if (!files.current.has(selection.file)) {
          const hash = await importFileHash(selection.file);
          if (controller.signal.aborted) return;
          if (hash) {
            files.current.set(selection.file, hash);
            const key = importOptionsKey(accountId, projectId, hash);
            const saved = readImportOptions(key);
            if (saved) {
              setSelection({ ...saved, file: selection.file });
              return;
            }
          }
        }
        const preview = await previewManuscript(
          api,
          projectId,
          selection,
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
            const restored = { ...saved, file: selection.file };
            setSelection(restored);
            return;
          }
        }
        setChecked({ selection, preview, attempt });
      } catch (error) {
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
  }, [api, accountId, projectId, selection, attempt, enabled]);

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

  const retryPreview = useCallback(() => setAttempt((value) => value + 1), []);

  function choose(next: Selection | undefined, changedFile = false) {
    if (activeWrite.current || uncertain) return;
    if (next) {
      const fileHash = files.current.get(next.file);
      if (fileHash) {
        setOptionsStored(
          keepImportOptions(
            importOptionsKey(accountId, projectId, fileHash),
            next,
          ),
        );
      } else if (!changedFile) {
        awaitingHash.current.add(next.file);
        setOptionsStored(false);
      } else {
        setOptionsStored(!awaitingHash.current.has(next.file));
      }
    }
    setSelection(next);
    setCheckError(undefined);
    setWriteError(undefined);
    if (changedFile) {
      setAttempt(0);
      setChecked(undefined);
      setChecking(false);
    }
  }

  async function write<T>(
    kind: "confirm" | "remove",
    dispatch: () => Promise<T>,
    done: (value: T) => void,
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
      if (!response) {
        setUncertain(kind);
        refresh();
        return false;
      }
      done(response);
      setUncertain(undefined);
      refresh();
      return true;
    } catch (error) {
      if (sessionError(error)) return false;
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

  function confirm(reviewAgain: () => void) {
    if (
      !current ||
      !pendingKey ||
      receipt ||
      activeWrite.current ||
      uncertain === "remove" ||
      differentPending
    )
      return Promise.resolve(false);
    const { preview } = current;
    pendingWrites.current.set(pendingKey, preview.import_id);
    const savedChoices = keepImportOptions(pendingKey, current.selection);
    const savedConfirmation = storePendingImport(pendingKey, preview.import_id);
    setOptionsStored(savedChoices && savedConfirmation);
    return write(
      "confirm",
      () => confirmManuscript(api, projectId, current.selection, preview),
      (result) => {
        clearPending(pendingKey);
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

  return {
    selection,
    choose,
    preview: checked?.preview,
    previewSelection: checked?.selection,
    current: current?.preview,
    checking,
    checkError,
    retryPreview,
    receipt,
    removal,
    busy,
    optionsStored,
    history,
    differentPending,
    pendingMatches,
    uncertain,
    writeError,
    refresh,
    confirm,
    remove,
  };
}
