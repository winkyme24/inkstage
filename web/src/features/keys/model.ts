import { ApiError } from "../../api/errors";
import type { components } from "../../api/schema";

export type Credential = components["schemas"]["CredentialOutput"];
export type CredentialCreate = components["schemas"]["CredentialCreate"];
export type CredentialPatch = components["schemas"]["CredentialPatch"];
export type ModelPreset = components["schemas"]["ModelPreset"];
export type PlaygroundResult = components["schemas"]["PlaygroundOutput"];
export type Tier = "text.fast" | "text.strong";

export const tiers = ["text.fast", "text.strong"] as const;
export const providers = ["anthropic", "openai", "openai_compatible"] as const;

export function apiMessage(error: unknown) {
  if (error instanceof ApiError && !error.code.startsWith("auth.")) {
    return error.message;
  }
  return undefined;
}
