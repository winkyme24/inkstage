export type SetupToken = { current: string | undefined };

export function captureSetupToken(
  location: Location,
  history: History,
): SetupToken {
  if (!/^\/setup\/?$/u.test(location.pathname) || !location.hash)
    return { current: undefined };
  const current =
    new URLSearchParams(location.hash.slice(1)).get("token") || undefined;
  history.replaceState(history.state, "", location.pathname + location.search);
  return { current };
}

export function watchSetupToken(token: SetupToken, changed: () => void) {
  function capture() {
    if (
      !/^\/setup\/?$/u.test(window.location.pathname) ||
      !window.location.hash
    )
      return;
    token.current = captureSetupToken(window.location, window.history).current;
    changed();
  }
  window.addEventListener("hashchange", capture);
  capture();
  return () => window.removeEventListener("hashchange", capture);
}
