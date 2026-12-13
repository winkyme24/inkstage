import { useLayoutEffect, useRef } from "react";

type Destination = () => HTMLElement | null | undefined;

export function useActionFocus() {
  const pending = useRef<{
    destination: Destination;
    opener: Element | null;
    afterDialog: boolean;
  }>(undefined);

  function restoreFocus() {
    const target = pending.current?.destination();
    if (!target?.isConnected || target.matches(":disabled")) return undefined;
    pending.current = undefined;
    return target;
  }

  useLayoutEffect(() => {
    if (!pending.current || pending.current.afterDialog) return;
    function focusWhenReady() {
      if (
        pending.current?.afterDialog ||
        document.querySelector('[role="dialog"][aria-modal="true"]')
      )
        return;
      const active = document.activeElement;
      if (
        active !== pending.current?.opener &&
        active !== document.body &&
        active?.id !== "main"
      ) {
        pending.current = undefined;
        return;
      }
      restoreFocus()?.focus();
    }
    focusWhenReady();
    if (!pending.current) return;
    // Some destinations mount after a child finishes reading its record.
    const observer = new MutationObserver(() => {
      focusWhenReady();
      if (!pending.current) observer.disconnect();
    });
    observer.observe(document.body, { childList: true, subtree: true });
    return () => observer.disconnect();
  });

  return {
    request: (destination: Destination) => {
      pending.current = {
        destination,
        opener: document.activeElement,
        afterDialog: false,
      };
    },
    afterDialog: (destination: Destination) => {
      pending.current = {
        destination,
        opener: document.activeElement,
        afterDialog: true,
      };
    },
    restoreFocus,
  };
}
