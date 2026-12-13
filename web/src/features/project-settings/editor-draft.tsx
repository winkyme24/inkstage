import { ApiError } from "../../api/errors";

export function visibleError(error: unknown) {
  return error instanceof ApiError &&
    error.status !== 401 &&
    error.code !== "auth.password_change_required" &&
    error.code !== "auth.origin_not_allowed"
    ? error
    : undefined;
}
