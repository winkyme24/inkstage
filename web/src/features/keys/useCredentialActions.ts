import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { useSignedInUser } from "../../shell/user-context";
import { credentialKeys } from "./keys";
import { apiMessage, tiers } from "./model";
import type { Credential } from "./model";
import type { CredentialFormProps } from "./CredentialForm";

type TestOutcome = Pick<Credential, "masked_key" | "tier_models"> & {
  passed: boolean;
};

export function canUseCredential(
  cache: QueryClient,
  userId: string,
  row: Credential,
) {
  if (row.status !== "active" || row.unreadable) return false;
  const outcome = cache.getQueryData<TestOutcome>(
    credentialKeys.testOutcome(userId, row.id),
  );
  return (
    !outcome ||
    outcome.passed ||
    outcome.masked_key !== row.masked_key ||
    tiers.some(
      (tier) => outcome.tier_models?.[tier] !== row.tier_models?.[tier],
    )
  );
}

export function useCredentialActions(loadPresets: boolean) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { id } = useSignedInUser();
  const cache = useQueryClient();
  const presets = useQuery({
    queryKey: credentialKeys.presets(id, i18n.language),
    enabled: loadPresets,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET("/api/model-presets", { signal });
      return data!;
    },
  });
  return {
    presets: presets.data ?? [],
    presetsLoading: loadPresets && presets.isPending,
    presetsError: apiMessage(presets.error),
    retryPresets: () => void presets.refetch(),
    create: async (body) => {
      const { data } = await api.POST("/api/me/credentials", { body });
      return data!;
    },
    update: async (identifier, body) => {
      const { data } = await api.PATCH("/api/me/credentials/{identifier}", {
        params: { path: { identifier } },
        body,
      });
      return data!;
    },
    test: async (credentialId, model, signal) => {
      const { data } = await api.POST("/api/playground/generate", {
        signal,
        body: {
          credential_id: credentialId,
          model,
          prompt: t("keys:testPrompt"),
          max_tokens: 12,
          stream: false,
        },
      });
      if (!data || typeof data === "string")
        throw new ApiError(0, "unexpected", t("errors:writeOutcomeUnknown"));
      return data;
    },
    onChanged: () => {
      void cache.invalidateQueries({ queryKey: credentialKeys.scope(id) });
    },
    onComplete: (row, tested, passed) => {
      if (!tested) return;
      cache.setQueryData<TestOutcome>(credentialKeys.testOutcome(id, row.id), {
        masked_key: row.masked_key,
        tier_models: row.tier_models,
        passed,
      });
      void cache.invalidateQueries({ queryKey: credentialKeys.scope(id) });
    },
  } satisfies Partial<CredentialFormProps>;
}
