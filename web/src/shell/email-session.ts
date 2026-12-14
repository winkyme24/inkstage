import type { Api } from "../api/client";
import { ApiError } from "../api/errors";
import type { SessionUser } from "./session-types";

export async function readSessionUser(
  api: Api,
  signal?: AbortSignal,
): Promise<SessionUser | undefined> {
  const options = { signal, cache: "no-store" } as const;
  try {
    return (await api.GET("/api/current-user", options)).data;
  } catch (error) {
    if (
      !(error instanceof ApiError) ||
      error.code !== "auth.password_change_required"
    )
      throw error;
  }
  // The email identity exposes its own profile while a password change is pending.
  const { data } = await api.GET("/api/auth/me", options);
  if (!data) return undefined;
  const { id, locale, display_name, must_change_password } = data;
  return { id, locale, display_name, must_change_password };
}
