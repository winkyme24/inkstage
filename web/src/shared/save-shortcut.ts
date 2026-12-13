import type { KeyboardEvent } from "react";

export function isSaveShortcut(event: KeyboardEvent<HTMLElement>) {
  return (
    event.target instanceof Node &&
    event.currentTarget.contains(event.target) &&
    isSaveKey(event.nativeEvent)
  );
}

export function isSaveKey(event: globalThis.KeyboardEvent) {
  return (
    (event.ctrlKey || event.metaKey) &&
    !event.altKey &&
    !event.shiftKey &&
    !event.isComposing &&
    event.keyCode !== 229 &&
    event.key.toLowerCase() === "s"
  );
}
