import { useLayoutEffect, useRef } from "react";

type Destination = () => HTMLElement | null | undefined;

export function useActionFocus() {
  const pending = useRef<Destination>(undefined);

  function restoreFocus() {
    const target = pending.current?.();
    if (!target?.isConnected || target.matches(":disabled")) return undefined;
    pending.current = undefined;
    return target;
  }

  useLayoutEffect(() => {
    if (!document.querySelector('[role="dialog"][aria-modal="true"]'))
      restoreFocus()?.focus();
  });

  return {
    request: (destination: Destination) => {
      pending.current = destination;
    },
    restoreFocus,
  };
}
