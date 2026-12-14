export type SetupToken = { current: string | undefined };

export function captureSetupToken(
  location: Location,
  history: History,
): SetupToken {
  if (!location.hash.startsWith("#token=")) return { current: undefined };
  const current =
    new URLSearchParams(location.hash.slice(1)).get("token") || undefined;
  history.replaceState(history.state, "", location.pathname + location.search);
  return { current };
}

export function watchSetupToken(token: SetupToken, changed: () => void) {
  function capture() {
    if (!window.location.hash.startsWith("#token=")) return;
    token.current = captureSetupToken(window.location, window.history).current;
    changed();
  }
  window.addEventListener("hashchange", capture);
  capture();
  return () => window.removeEventListener("hashchange", capture);
}
