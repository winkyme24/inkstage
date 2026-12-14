import type { Api } from "../api/client";
import type { components } from "../api/schema";
import { registeredSignIn } from "./sign-in";

export function saveAccountLocale(
  api: Api,
  locale: components["schemas"]["Locale"],
) {
  const path = registeredSignIn()
    ? "/api/current-user/locale"
    : "/api/local/settings/locale";
  return api.PUT(path, { body: { locale } });
}
