import { useCallback, useLayoutEffect, useRef } from "react";

let activeGuard: ((event: PopStateEvent) => void) | undefined;

// The route module loads before BrowserRouter attaches its history listener.
// Decide whether to leave before the router can unmount and clear the form.
function beforeRouteChange(event: PopStateEvent) {
  activeGuard?.(event);
}

if (typeof window !== "undefined") {
  window.addEventListener("popstate", beforeRouteChange);
  import.meta.hot?.dispose(() =>
    window.removeEventListener("popstate", beforeRouteChange),
  );
}

export function useDiscardGuard(
  locationKey: string,
  message: string,
  blocked: boolean,
) {
  const dirty = useRef(false);
  const closing = useRef(false);

  useLayoutEffect(() => {
    let openIndex = window.history.state?.idx as number | undefined;
    let restoring = false;

    function beforeBack(event: PopStateEvent) {
      const nextIndex = event.state?.idx as number | undefined;
      if (
        !restoring &&
        !closing.current &&
        openIndex !== undefined &&
        nextIndex !== undefined &&
        nextIndex < openIndex &&
        (blocked || (dirty.current && !window.confirm(message)))
      ) {
        // Keep the editor mounted while history returns to its current entry.
        event.stopImmediatePropagation();
        restoring = true;
        window.history.go(openIndex - nextIndex);
        return;
      }
      restoring = false;
      closing.current = false;
      openIndex = nextIndex;
    }

    activeGuard = beforeBack;
    return () => {
      if (activeGuard === beforeBack) activeGuard = undefined;
    };
  }, [locationKey, blocked, message]);

  return {
    allowClose: () => !dirty.current || window.confirm(message),
    allowBack: () => {
      closing.current = true;
    },
    setDirty: useCallback((changed: boolean) => {
      dirty.current = changed;
    }, []),
  };
}
