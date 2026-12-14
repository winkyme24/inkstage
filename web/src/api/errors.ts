import type { i18n } from "i18next";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly params: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export async function responseError(response: Response, language: i18n) {
  const body: unknown = await response.json().catch(() => undefined);
  const error = isRecord(body) ? body.error : undefined;
  if (
    isRecord(error) &&
    typeof error.code === "string" &&
    typeof error.message === "string" &&
    isRecord(error.params)
  ) {
    return new ApiError(
      response.status,
      error.code,
      error.code === "feature.locked"
        ? language.t("errors:featureLocked")
        : error.message,
      error.params,
    );
  }
  return new ApiError(
    response.status,
    "unexpected",
    language.t("errors:unexpected"),
  );
}

export const validationKeys = [
  "errors:validation.missing",
  "errors:validation.string_type",
  "errors:validation.too_short",
  "errors:validation.too_long",
  "errors:validation.string_too_short",
  "errors:validation.string_too_long",
  "errors:validation.string_pattern_mismatch",
  "errors:validation.value_error",
  "errors:validation.assist_anchor_shape",
  "errors:validation.assist_anchor_order",
  "errors:validation.assist_purpose_required",
  "errors:validation.assist_nothing_to_arrange",
  "errors:validation.reference_missing",
] as const;

export const providerCauseKeys = [
  "errors:provider.AuthFailed",
  "errors:provider.AccessDenied",
  "errors:provider.RateLimited",
  "errors:provider.InvalidRequest",
  "errors:provider.ProviderUnavailable",
  "errors:provider.Timeout",
] as const;

function lookup<Key extends string>(
  keys: readonly Key[],
  prefix: string,
  type: string,
) {
  return keys.find((key) => key === prefix + type);
}

export function fieldErrors(
  error: ApiError,
  language: i18n,
  fields: readonly string[],
) {
  const messages: Record<string, string> = {};
  const { errors } = error.params;
  if (error.code !== "validation_failed" || !Array.isArray(errors))
    return messages;

  for (const entry of errors) {
    if (
      !isRecord(entry) ||
      typeof entry.field !== "string" ||
      typeof entry.type !== "string"
    )
      continue;
    const field = entry.field.replace(/^body\./u, "");
    if (!fields.includes(field) || messages[field]) continue;
    if (
      field === "new_password" &&
      (entry.type === "too_short" || entry.type === "string_too_short")
    ) {
      messages[field] = language.t("auth:newPasswordTooShort");
      continue;
    }
    const key = lookup(validationKeys, "errors:validation.", entry.type);
    messages[field] = key
      ? language.getFixedT(language.language)(key)
      : language.t("errors:validation.other");
  }
  return messages;
}

export function providerCauseMessage(cause: string, language: i18n) {
  const key = lookup(providerCauseKeys, "errors:provider.", cause);
  return key
    ? language.getFixedT(language.language)(key)
    : language.t("errors:provider.other");
}
