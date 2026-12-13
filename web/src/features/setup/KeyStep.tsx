import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError } from "../../api/errors";
import { useApi } from "../../shell/api-context";
import { credentialKeys } from "../keys/keys";
import { CredentialForm } from "../keys/public";
import { setupKeys } from "./keys";
import styles from "./Setup.module.css";

export function KeyStep({
  userId,
  next,
}: {
  userId: string;
  next: (skipped: boolean) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const cache = useQueryClient();
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const presets = useQuery({
    queryKey: setupKeys.presets(userId, i18n.language),
    queryFn: async ({ signal }) =>
      (await api.GET("/api/model-presets", { signal })).data!,
  });

  return (
    <>
      <CredentialForm
        presentation="setup"
        presets={presets.data ?? []}
        presetsLoading={presets.isPending}
        presetsError={
          presets.error instanceof ApiError ? presets.error.message : undefined
        }
        retryPresets={() => void presets.refetch()}
        create={async (body) =>
          (await api.POST("/api/me/credentials", { body })).data!
        }
        update={async (identifier, body) =>
          (
            await api.PATCH("/api/me/credentials/{identifier}", {
              params: { path: { identifier } },
              body,
            })
          ).data!
        }
        test={async (credentialId, model) => {
          const { data } = await api.POST("/api/playground/generate", {
            body: {
              credential_id: credentialId,
              model,
              prompt: t("keys:testPrompt"),
              max_tokens: 12,
              stream: false,
            },
          });
          if (!data || typeof data === "string")
            throw new ApiError(
              0,
              "unexpected",
              t("errors:writeOutcomeUnknown"),
            );
          return data;
        }}
        onChanged={() =>
          void cache.invalidateQueries({
            queryKey: credentialKeys.scope(userId),
          })
        }
        onBusyChange={setBusy}
        onComplete={() => setSaved(true)}
      />
      <div className={styles.actions}>
        <button
          type="button"
          className={styles.quiet}
          disabled={busy}
          onClick={() => next(!saved)}
        >
          {t("setup:skip")}
        </button>
        <button
          type="button"
          className={styles.primary}
          disabled={!saved || busy}
          onClick={() => next(false)}
        >
          {t("setup:next")} <span aria-hidden="true">›</span>
        </button>
      </div>
    </>
  );
}
