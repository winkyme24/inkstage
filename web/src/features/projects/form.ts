import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiError } from "../../api/errors";

export function visibleError(error: unknown): ApiError | undefined {
  if (error instanceof DOMException && error.name === "AbortError") return;
  if (!(error instanceof ApiError)) throw error;
  if (
    error.code === "auth.authentication_required" ||
    error.code === "auth.password_change_required" ||
    error.code === "auth.origin_not_allowed"
  )
    return;
  return error;
}

export function useScreenForm(dirty: boolean) {
  const element = useRef<HTMLFormElement>(null);
  const composing = useRef(false);
  const running = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  useLayoutEffect(() => {
    if (!error) return;
    const form = element.current;
    (
      form?.querySelector<HTMLElement>('[aria-invalid="true"]') ??
      form?.querySelector<HTMLElement>("input, select, button")
    )?.focus();
  }, [error]);

  useEffect(() => {
    if (!dirty && !busy) return;
    const veto = (event: Event) => event.preventDefault();
    window.addEventListener("inkstage:before-asset-reload", veto);
    return () =>
      window.removeEventListener("inkstage:before-asset-reload", veto);
  }, [dirty, busy]);

  function submit(save: () => Promise<void>) {
    return async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (composing.current || running.current) return;
      running.current = true;
      setBusy(true);
      setError(undefined);
      try {
        await save();
      } catch (failure) {
        setError(visibleError(failure));
      } finally {
        running.current = false;
        setBusy(false);
      }
    };
  }

  return {
    element,
    busy,
    error,
    submit,
    composition: {
      onCompositionStart() {
        composing.current = true;
      },
      onCompositionEnd() {
        composing.current = false;
      },
      onKeyDown(event: React.KeyboardEvent<HTMLFormElement>) {
        if (
          event.key === "Enter" &&
          (composing.current ||
            event.nativeEvent.isComposing ||
            event.keyCode === 229)
        ) {
          event.preventDefault();
        }
      },
    },
  };
}
