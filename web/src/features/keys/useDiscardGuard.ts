import { useCallback, useEffect, useRef } from "react";

export function useDiscardGuard(
  locationKey: string,
  message: string,
  blocked: boolean,
) {
  const dirty = useRef(false);
  const closing = useRef(false);

  useEffect(() => {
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

    window.addEventListener("popstate", beforeBack, true);
    return () => window.removeEventListener("popstate", beforeBack, true);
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
