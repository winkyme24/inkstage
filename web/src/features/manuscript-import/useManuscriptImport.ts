import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import {
  confirmManuscript,
  previewManuscript,
  removeManuscript,
  sessionError,
} from "./api";
import type { Preview, Receipt, Removal, Selection } from "./api";

type Checked = { selection: Selection; preview: Preview; attempt: number };

export function useManuscriptImport(
  projectId: string,
  refreshScenes: () => void,
) {
  const api = useApi();
  const [selection, setSelection] = useState<Selection>();
  const [checked, setChecked] = useState<Checked>();
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<ApiError>();
  const [attempt, setAttempt] = useState(0);
  const [writeError, setWriteError] = useState<ApiError>();
  const [receipt, setReceipt] = useState<Receipt>();
  const [removal, setRemoval] = useState<Removal>();
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState<"confirm" | "remove">();
  const activeWrite = useRef(false);
  const enabled = attempt > 0 && !receipt && !uncertain;
  const current =
    checked?.selection === selection && checked?.attempt === attempt
      ? checked
      : undefined;

  useEffect(() => {
    if (!selection || !enabled) return;
    const controller = new AbortController();
    setChecking(true);
    setCheckError(undefined);
    const timer = setTimeout(async () => {
      try {
        const preview = await previewManuscript(
          api,
          projectId,
          selection,
          controller.signal,
        );
        if (!controller.signal.aborted)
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
  }, [api, projectId, selection, attempt, enabled]);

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
    reviewAgain?: () => void,
  ) {
    if (activeWrite.current || uncertain) return false;
    activeWrite.current = true;
    setBusy(true);
    setWriteError(undefined);
    try {
      const response = await dispatch();
      if (!response) {
        setUncertain(kind);
        refreshScenes();
        return false;
      }
      done(response);
      refreshScenes();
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
        refreshScenes();
      }
      if (error instanceof ApiError) {
        setWriteError(error);
        if (
          kind === "confirm" &&
          ["import.preview_changed", "import.difference_unaccepted"].includes(
            error.code,
          )
        ) {
          retryPreview();
          reviewAgain?.();
        }
      }
      return false;
    } finally {
      activeWrite.current = false;
      setBusy(false);
    }
  }

  function confirm(reviewAgain: () => void) {
    if (!current || receipt) return Promise.resolve(false);
    return write(
      "confirm",
      () =>
        confirmManuscript(api, projectId, current.selection, current.preview),
      setReceipt,
      reviewAgain,
    );
  }

  function remove() {
    if (!receipt || removal) return Promise.resolve(false);
    return write(
      "remove",
      () => removeManuscript(api, projectId, receipt.import_id),
      setRemoval,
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
    uncertain,
    writeError,
    confirm,
    remove,
  };
}
