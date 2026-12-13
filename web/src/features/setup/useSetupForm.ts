import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { ApiError } from "../../api/errors";

export function useSetupForm() {
  const running = useRef(false);
  const dirty = useRef(false);
  const composing = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();

  useEffect(() => {
    function keepForm(event: Event) {
      if (!dirty.current && !running.current) return;
      event.preventDefault();
      if (event.type === "beforeunload")
        (event as BeforeUnloadEvent).returnValue = "";
    }
    window.addEventListener("inkstage:before-asset-reload", keepForm);
    window.addEventListener("beforeunload", keepForm);
    return () => {
      window.removeEventListener("inkstage:before-asset-reload", keepForm);
      window.removeEventListener("beforeunload", keepForm);
    };
  }, []);

  function submit(
    save: (values: FormData, form: HTMLFormElement) => Promise<void | false>,
  ) {
    return async (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (running.current || composing.current) return;
      const form = event.currentTarget;
      running.current = true;
      setBusy(true);
      setError(undefined);
      try {
        if ((await save(new FormData(form), form)) !== false)
          dirty.current = false;
      } catch (failure) {
        if (failure instanceof ApiError) {
          if (!failure.code.startsWith("auth.")) setError(failure);
        } else if (!(
          failure instanceof DOMException && failure.name === "AbortError"
        )) {
          throw failure;
        }
      } finally {
        running.current = false;
        setBusy(false);
      }
    };
  }

  return {
    busy,
    error,
    submit,
    events: {
      onChange: () => {
        dirty.current = true;
      },
      onCompositionStart: () => {
        composing.current = true;
      },
      onCompositionEnd: () => {
        composing.current = false;
      },
      onKeyDown: (event: KeyboardEvent<HTMLFormElement>) => {
        if (
          event.key === "Enter" &&
          (composing.current ||
            event.nativeEvent.isComposing ||
            event.keyCode === 229)
        )
          event.preventDefault();
      },
    },
  };
}
